/**
 * `#home` 今日工作台（v1.1 轨道 A1 + v1.3 轨道 E1 资讯雷达飞轮，懒加载独立 chunk，app.js +0 B）。
 *
 * 首屏单请求 `GET /api/studio/home`，汇总：
 * - 快捷行动栏（新建文章 / 书稿台 / 视觉与视频 / 发布中心）
 * - 四格关键指标（待审文章 / 未读素材 / 进行中任务 / 今日 AI 调用与缓存命中）
 * - 今日资讯雷达可视化飞轮卡片（懒加载 `home_radar_card.ts`，缺目录优雅隐藏）
 * - 最近编辑文章 Top 5（点击直达 `#article?path=...&tab=edit`）
 * - 最近长篇书稿 Top 3（点击直达 `#book?slug=...`）
 * - 进行中与近期任务（支持一键取消运行中任务）
 */

import { formatErrorMessage } from '../core/error_map';

interface HomeArticle {
  path: string;
  title: string;
  status: string;
  updated_at?: string;
}

interface HomeBook {
  slug: string;
  title: string;
  chapters?: number;
  words?: number;
  updated_at?: string;
}

interface HomeJob {
  id: string;
  kind?: string;
  status: string;
  progress?: string;
  error?: string;
}

interface HomeRadarSummary {
  available?: boolean;
  date?: string;
  source_file?: string;
  selected?: number;
  already_imported?: number;
  would_import?: number;
}

interface HomePayload {
  recent_articles: HomeArticle[];
  recent_books: HomeBook[];
  active_jobs: HomeJob[];
  recent_jobs: HomeJob[];
  radar_summary?: HomeRadarSummary;
  counts: {
    articles_total?: number;
    total_articles?: number;
    pending_review?: number;
    unread_materials?: number;
    materials_total?: number;
    active_jobs?: number;
    total_books?: number;
  };
  today_usage: {
    calls?: number;
    hits?: number;
    cache_hit_rate?: number;
    tokens_in?: number;
    tokens_out?: number;
    chars_in?: number;
    chars_out?: number;
  };
}

function esc(v: unknown): string {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtTokens(n: number): string {
  if (!n) return '0';
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

const STATUS_ZH: Record<string, string> = {
  draft: '草稿',
  pending: '待审',
  reviewed: '已审',
  published: '已发布',
  archived: '已归档',
  queued: '排队中',
  running: '运行中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

let bound = false;

async function fetchHome(): Promise<HomePayload> {
  const res = await fetch('/api/studio/home', { headers: { Accept: 'application/json' } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(formatErrorMessage(data?.error || data?.message || `HTTP ${res.status}`, '今日工作台加载失败'));
  }
  return data as HomePayload;
}

function renderHome(host: HTMLElement, data: HomePayload): void {
  const c = data.counts || {};
  const u = data.today_usage || {};
  const tokTotal = (u.tokens_in || 0) + (u.tokens_out || 0);
  const hitPct = Math.round((u.cache_hit_rate || 0) * 100);
  const articles = data.recent_articles || [];
  const books = data.recent_books || [];
  const jobs = (data.active_jobs || []).length ? data.active_jobs : (data.recent_jobs || []).slice(0, 5);
  const articlesTotal = c.articles_total ?? c.total_articles ?? articles.length;
  const activeJobsCount = c.active_jobs ?? (data.active_jobs || []).length;
  const hasRadar = Boolean(data.radar_summary?.available && (data.radar_summary?.selected ?? 0) > 0);

  host.innerHTML = `
<div class="home-shell" style="display:flex;flex-direction:column;gap:20px">
  <div class="view-head">
    <div>
      <h1 class="view-title">今日工作台</h1>
      <p class="view-sub">继续最近的创作、处理待审稿件与未读素材，一目了然掌控任务与 AI 用量</p>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <a class="btn btn-primary" href="#compose">新建 / 创作文章</a>
      <a class="btn" href="#book">打开书稿台</a>
      <a class="btn" href="#design">视觉与视频</a>
      <a class="btn" href="#publish">发布中心</a>
      <button class="btn btn-ghost" type="button" data-home-act="refresh">刷新</button>
    </div>
  </div>

  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px">
    <a class="card" href="#publish?filter=pending" style="padding:14px 16px;color:inherit">
      <div class="muted" style="font-size:12px">待审文章</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px;color:var(--vermilion)">${c.pending_review ?? 0}</div>
      <div class="muted" style="font-size:12px;margin-top:2px">文章总数 ${articlesTotal}</div>
    </a>
    <a class="card" href="#material?tab=unread" style="padding:14px 16px;color:inherit">
      <div class="muted" style="font-size:12px">未读素材</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px;color:var(--indigo)">${c.unread_materials ?? 0}</div>
      <div class="muted" style="font-size:12px;margin-top:2px">素材库总量 ${c.materials_total ?? 0}</div>
    </a>
    <div class="card" style="padding:14px 16px">
      <div class="muted" style="font-size:12px">进行中任务</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px;color:${activeJobsCount > 0 ? 'var(--amber)' : 'var(--jade)'}">${activeJobsCount}</div>
      <div class="muted" style="font-size:12px;margin-top:2px">近期记录 ${(data.recent_jobs || []).length} 条</div>
    </div>
    <a class="card" href="#insight" style="padding:14px 16px;color:inherit">
      <div class="muted" style="font-size:12px">今日 AI 调用</div>
      <div style="font-size:28px;font-weight:700;margin-top:4px">${u.calls ?? 0} <span style="font-size:13px;font-weight:500;color:var(--ink-2)">次</span></div>
      <div class="muted" style="font-size:12px;margin-top:2px">${fmtTokens(tokTotal)} tok · 缓存命中 ${hitPct}%</div>
    </a>
  </div>

  ${hasRadar ? '<section class="action-group" style="margin:0" data-home-radar-host></section>' : ''}

  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px">
    <section class="action-group" style="margin:0">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
        <h3 class="action-title" style="margin:0">最近编辑文章</h3>
        <a href="#publish" style="font-size:12px;display:inline-flex;align-items:center;min-height:24px">全部文章 →</a>
      </div>
      ${articles.length ? `<div style="display:flex;flex-direction:column;gap:8px">${articles.map((a) => `
        <a href="#article?path=${encodeURIComponent(a.path)}&tab=edit" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border:1px solid var(--line-1);border-radius:var(--radius-btn);color:inherit;background:var(--paper-0)">
          <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500">${esc(a.title || a.path)}</span>
          <span class="badge ${esc(a.status || 'draft')}">${esc(STATUS_ZH[a.status] || a.status || '草稿')}</span>
        </a>
      `).join('')}</div>` : `<div class="muted" style="padding:14px 0;font-size:13px">暂无文章，点击上方「新建 / 创作文章」开始第一篇。</div>`}
    </section>

    <div style="display:flex;flex-direction:column;gap:16px">
      <section class="action-group" style="margin:0">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
          <h3 class="action-title" style="margin:0">最近书稿</h3>
          <a href="#book" style="font-size:12px;display:inline-flex;align-items:center;min-height:24px">书稿台 →</a>
        </div>
        ${books.length ? `<div style="display:flex;flex-direction:column;gap:8px">${books.map((b) => `
          <a href="#book?slug=${encodeURIComponent(b.slug)}" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border:1px solid var(--line-1);border-radius:var(--radius-btn);color:inherit;background:var(--paper-0)">
            <span style="font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(b.title || b.slug)}</span>
            <span class="muted" style="font-size:12px;flex:none">${b.chapters ?? 0} 章 · ${b.words ?? 0} 字</span>
          </a>
        `).join('')}</div>` : `<div class="muted" style="padding:10px 0;font-size:13px">暂无长篇书稿，前往 <a href="#book" style="display:inline-flex;align-items:center;min-height:24px">书稿台</a> 新建或导入。</div>`}
      </section>

      <section class="action-group" style="margin:0">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
          <h3 class="action-title" style="margin:0">${(data.active_jobs || []).length ? '进行中任务' : '近期后台任务'}</h3>
        </div>
        ${jobs.length ? `<div style="display:flex;flex-direction:column;gap:6px">${jobs.map((j) => `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);font-size:12px">
            <div style="min-width:0;flex:1">
              <span class="badge ${esc(j.status)}">${esc(STATUS_ZH[j.status] || j.status)}</span>
              <span style="margin-left:6px;font-family:var(--font-mono)">${esc(j.kind || j.id)}</span>
              ${j.progress ? `<span class="muted" style="margin-left:6px">${esc(j.progress)}</span>` : ''}
            </div>
            ${(j.status === 'running' || j.status === 'queued') ? `<button class="btn btn-sm" type="button" data-home-cancel="${esc(j.id)}">取消</button>` : ''}
          </div>
        `).join('')}</div>` : `<div class="muted" style="padding:10px 0;font-size:13px">当前无后台任务。</div>`}
      </section>
    </div>
  </div>
</div>`;

  const radarHost = host.querySelector<HTMLElement>('[data-home-radar-host]');
  if (radarHost) {
    void import('./home_radar_card').then(({ mountHomeRadarCard }) =>
      mountHomeRadarCard(radarHost, { onUpdated: () => void mountHomeView() }),
    );
  }
}

export async function mountHomeView(): Promise<void> {
  const host = document.getElementById('view-home');
  if (!host) return;
  if (!bound) {
    bound = true;
    host.addEventListener('click', async (e) => {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      if (target.closest('[data-home-act="refresh"]')) {
        await mountHomeView();
        return;
      }
      const cancelBtn = target.closest('[data-home-cancel]') as HTMLButtonElement | null;
      if (cancelBtn) {
        const jobId = cancelBtn.getAttribute('data-home-cancel') || '';
        if (!jobId) return;
        cancelBtn.disabled = true;
        try {
          await fetch('/api/jobs/cancel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ job_id: jobId, confirm: true }),
          });
          await mountHomeView();
        } finally {
          cancelBtn.disabled = false;
        }
      }
    });
  }
  host.innerHTML = '<div class="skel" style="padding:16px"><div class="skel-line w45"></div><div class="skel-line w90" style="margin-top:12px"></div><div class="skel-line w70" style="margin-top:8px"></div></div>';
  try {
    const data = await fetchHome();
    renderHome(host, data);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    host.innerHTML = `<div class="notice-card is-error"><div><h3>今日工作台加载失败</h3><p>${esc(msg)}</p><div class="n-act"><button class="btn btn-primary" type="button" data-home-act="refresh">重试</button></div></div></div>`;
  }
}
