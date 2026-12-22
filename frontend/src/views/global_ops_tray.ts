/**
 * 全局「任务进度 + AI 成本托盘」（v1.1 轨道 A2，懒加载独立 chunk，app.js +0 B）。
 *
 * 挂载于顶栏 `#ops-tray-wrap`：
 * - 活体胶囊 `#ops-tray-label`：`运行中 N · 今日 X 次 · Y tok`
 * - 点击展开 `#ops-tray-pop`：
 *   1. 运行中 / 近期任务列表（支持一键调用 `POST /api/jobs/cancel`）
 *   2. AI 用量摘要（支持 `今日` / `近 7 天` 切换，数据源 `GET /api/ai/usage/summary`；F79 零内容零 Key）
 */

import './global_ops_tray.css';

export interface UsageTaskRow {
  task: string;
  calls: number;
  hits: number;
  tokens_in: number;
  tokens_out: number;
}

export interface UsageSummaryNormalized {
  window: string;
  calls: number;
  hits: number;
  cache_hit_rate: number;
  tokens_in: number;
  tokens_out: number;
  chars_in: number;
  chars_out: number;
  by_task: UsageTaskRow[];
}

export function normalizeUsageSummary(raw: unknown): UsageSummaryNormalized {
  const obj = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  const src = (obj.totals && typeof obj.totals === 'object' ? obj.totals : obj) as Record<string, unknown>;
  const num = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : Number(v) || 0);
  const byTaskRaw = obj.by_task;
  let byTask: UsageTaskRow[] = [];
  if (Array.isArray(byTaskRaw)) {
    byTask = byTaskRaw
      .filter((r): r is Record<string, unknown> => Boolean(r && typeof r === 'object'))
      .map((r) => ({
        task: String(r.task || 'unknown'),
        calls: num(r.calls),
        hits: num(r.hits),
        tokens_in: num(r.tokens_in),
        tokens_out: num(r.tokens_out),
      }));
  } else if (byTaskRaw && typeof byTaskRaw === 'object') {
    byTask = Object.entries(byTaskRaw as Record<string, Record<string, unknown>>).map(([task, st]) => ({
      task,
      calls: num(st?.calls),
      hits: num(st?.hits),
      tokens_in: num(st?.tokens_in),
      tokens_out: num(st?.tokens_out),
    }));
  }
  return {
    window: String(obj.window || 'today'),
    calls: num(src.calls),
    hits: num(src.hits),
    cache_hit_rate: num(src.cache_hit_rate),
    tokens_in: num(src.tokens_in),
    tokens_out: num(src.tokens_out),
    chars_in: num(src.chars_in),
    chars_out: num(src.chars_out),
    by_task: byTask,
  };
}

interface JobRow {
  id: string;
  kind?: string;
  status: string;
  progress?: string;
  error?: string;
}

let mounted = false;
let currentWindow: 'today' | '7d' = 'today';
let lastUsage: UsageSummaryNormalized | null = null;
let lastJobs: JobRow[] = [];

function esc(v: unknown): string {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtTok(n: number): string {
  if (!n) return '0';
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

async function fetchOpsData(win: 'today' | '7d'): Promise<void> {
  const [jobsRes, usageRes] = await Promise.all([
    fetch('/api/jobs?limit=20').then((r) => (r.ok ? r.json() : { jobs: [] })).catch(() => ({ jobs: [] })),
    fetch(`/api/ai/usage/summary?window=${win}`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
  ]);
  lastJobs = Array.isArray(jobsRes?.jobs) ? jobsRes.jobs : Array.isArray(jobsRes) ? jobsRes : [];
  if (usageRes && typeof usageRes === 'object') {
    lastUsage = normalizeUsageSummary(usageRes);
  }
  paintPill();
  const pop = document.getElementById('ops-tray-pop');
  if (pop && !pop.hidden) paintPop(pop);
}

function paintPill(): void {
  const label = document.getElementById('ops-tray-label');
  const btn = document.getElementById('ops-tray-btn');
  if (!label || !btn) return;
  const active = lastJobs.filter((j) => j.status === 'running' || j.status === 'queued').length;
  const calls = lastUsage?.calls ?? 0;
  const toks = (lastUsage?.tokens_in ?? 0) + (lastUsage?.tokens_out ?? 0);
  label.textContent = `运行中 ${active} · ${currentWindow === 'today' ? '今日' : '7日'} ${calls} 次${toks ? ` · ${fmtTok(toks)} tok` : ''}`;
  btn.classList.toggle('has-running', active > 0);
}

function paintPop(pop: HTMLElement): void {
  const active = lastJobs.filter((j) => j.status === 'running' || j.status === 'queued');
  const recent = lastJobs.slice(0, 6);
  const u = lastUsage;
  const tokTotal = (u?.tokens_in ?? 0) + (u?.tokens_out ?? 0);
  const hitPct = Math.round((u?.cache_hit_rate ?? 0) * 100);
  const topTasks = [...(u?.by_task || [])]
    .sort((a, b) => (b.calls || 0) - (a.calls || 0))
    .slice(0, 4);

  pop.innerHTML = `
<div style="display:flex;flex-direction:column;gap:10px;font-size:12px">
  <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line-1);padding-bottom:6px">
    <strong>任务进度与 AI 用量</strong>
    <div style="display:flex;gap:4px">
      <button type="button" class="btn btn-sm ${currentWindow === 'today' ? 'btn-primary' : 'btn-ghost'}" data-ops-win="today">今日</button>
      <button type="button" class="btn btn-sm ${currentWindow === '7d' ? 'btn-primary' : 'btn-ghost'}" data-ops-win="7d">近 7 天</button>
    </div>
  </div>
  <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;text-align:center">
    <div style="padding:6px;border-radius:6px;background:var(--paper-0);border:1px solid var(--line-1)">
      <div class="muted">调用</div>
      <div style="font-weight:700;font-size:15px">${u?.calls ?? 0}</div>
    </div>
    <div style="padding:6px;border-radius:6px;background:var(--paper-0);border:1px solid var(--line-1)">
      <div class="muted">Tokens</div>
      <div style="font-weight:700;font-size:15px">${fmtTok(tokTotal)}</div>
    </div>
    <div style="padding:6px;border-radius:6px;background:var(--paper-0);border:1px solid var(--line-1)">
      <div class="muted">缓存命中</div>
      <div style="font-weight:700;font-size:15px;color:var(--jade)">${hitPct}%</div>
    </div>
  </div>
  ${topTasks.length ? `<div>
    <div class="muted" style="margin-bottom:4px">按任务分布</div>
    ${topTasks.map((st) => `<div style="display:flex;justify-content:space-between;padding:2px 0"><span>${esc(st.task)}</span><span class="muted">${st.calls} 次 · ${fmtTok((st.tokens_in || 0) + (st.tokens_out || 0))} tok</span></div>`).join('')}
  </div>` : ''}
  <div style="border-top:1px solid var(--line-1);padding-top:8px">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px">
      <span class="muted">后台任务（运行中 ${active.length}）</span>
      <button type="button" class="btn btn-sm btn-ghost" data-ops-act="refresh">刷新</button>
    </div>
    ${recent.length ? recent.map((j) => `<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;padding:4px 0;border-bottom:1px solid color-mix(in srgb,var(--line-1) 50%,transparent)">
      <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><span class="badge ${esc(j.status)}">${esc(j.status)}</span> ${esc(j.kind || j.id)}</span>
      ${(j.status === 'running' || j.status === 'queued') ? `<button type="button" class="btn btn-sm" data-ops-cancel="${esc(j.id)}">取消</button>` : ''}
    </div>`).join('') : '<div class="muted">暂无任务记录</div>'}
  </div>
</div>`;
}

export function mountGlobalOpsTray(): void {
  if (mounted) return;
  const wrap = document.getElementById('ops-tray-wrap');
  const btn = document.getElementById('ops-tray-btn');
  const pop = document.getElementById('ops-tray-pop');
  if (!wrap || !btn || !pop) return;
  mounted = true;

  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    pop.hidden = !pop.hidden;
    if (!pop.hidden) {
      paintPop(pop);
      void fetchOpsData(currentWindow);
    }
  });

  pop.addEventListener('click', async (e) => {
    const target = e.target as HTMLElement | null;
    if (!target) return;
    const winBtn = target.closest('[data-ops-win]') as HTMLElement | null;
    if (winBtn) {
      const w = winBtn.getAttribute('data-ops-win') === '7d' ? '7d' : 'today';
      currentWindow = w;
      await fetchOpsData(currentWindow);
      return;
    }
    if (target.closest('[data-ops-act="refresh"]')) {
      await fetchOpsData(currentWindow);
      return;
    }
    const cancelBtn = target.closest('[data-ops-cancel]') as HTMLButtonElement | null;
    if (cancelBtn) {
      const jobId = cancelBtn.getAttribute('data-ops-cancel') || '';
      if (!jobId) return;
      cancelBtn.disabled = true;
      try {
        await fetch('/api/jobs/cancel', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ job_id: jobId, confirm: true }),
        });
        await fetchOpsData(currentWindow);
      } finally {
        cancelBtn.disabled = false;
      }
    }
  });

  document.addEventListener('click', (e) => {
    const target = e.target as Node | null;
    if (!pop.hidden && target && !wrap.contains(target)) {
      pop.hidden = true;
    }
  });

  void fetchOpsData(currentWindow);
}
