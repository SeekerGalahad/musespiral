/**
 * 拆书实验室 · 精准额度估算卡 + 四阶段实时进度条与遥测组件（仅由 deconstruct_panel.ts 懒加载）。
 */
import { getJSON, postJSON, waitForJob, type RequestOptions } from '../core/api';
import { escHtml } from '../core/dom';
import { on as sseOn } from '../core/sse';
import './deconstruct_progress.css';

export interface QuotaPlan {
  profile?: string;
  is_local?: boolean;
  phase_breakdown?: { phase1?: number; phase2?: number; phase3?: number };
  chars_total?: number;
  pending_chars?: number;
  cached_chapters?: number;
  estimated_calls?: number;
  estimated_tokens_in?: number;
  estimated_tokens_out?: number;
  estimated_minutes_min?: number;
  estimated_minutes_max?: number;
  daily_calls_used?: number;
  daily_calls_limit?: number;
  daily_out_chars_used?: number;
  daily_out_chars_limit?: number;
  reasoning_tip?: string;
}

export interface ProgressMeta {
  phase_key?: string;
  calls?: number;
  cache_hits?: number;
  chars_in?: number;
  chars_out?: number;
  tokens_in?: number;
  tokens_out?: number;
  tokens_reasoning?: number;
  tokens_cached?: number;
  elapsed_s?: number;
}

export interface ProgressSnapshot {
  done: number;
  total: number;
  stage: string;
  meta: ProgressMeta;
}

export function fmtCount(n: unknown): string {
  const num = Number(n);
  if (!Number.isFinite(num) || num <= 0) return '0';
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(2)}M`;
  if (num >= 10_000) return `${(num / 10_000).toFixed(1)}万`;
  return Math.round(num).toLocaleString('zh-CN');
}

export function fmtDuration(seconds: number): string {
  const sec = Math.max(0, Math.round(seconds));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`;
  if (m > 0) return `${m}m ${String(s).padStart(2, '0')}s`;
  return `${s}s`;
}

export function computePercent(done: number, total: number): number {
  if (!Number.isFinite(total) || total <= 0) return 0;
  const pct = Math.round((Math.max(0, done) / total) * 100);
  return Math.min(100, Math.max(0, pct));
}

export function estimateEtaSeconds(done: number, total: number, elapsedSec: number, baseDone = 0): number | null {
  if (!Number.isFinite(total) || total <= 0 || done >= total) return null;
  const progressed = done - baseDone;
  if (progressed <= 0 || elapsedSec < 2) return null;
  const rate = progressed / elapsedSec;
  if (rate <= 0) return null;
  return Math.max(1, Math.round((total - done) / rate));
}

export function phaseIndexOf(phaseKey: string): number {
  const k = String(phaseKey || '').toLowerCase();
  if (k.startsWith('phase4') || k === 'ready') return 3;
  if (k.startsWith('phase3')) return 2;
  if (k.startsWith('phase2') || k === 'awaiting_review') return 1;
  return 0;
}

export function renderQuotaPlanCard(plan: {
  mode?: string;
  book_hash?: string;
  chapters?: number;
  calls?: number;
  estimated_calls?: number;
  cached_chapters?: number;
  cached_ledgers?: number;
  chars_total?: number;
  quota_plan?: QuotaPlan;
  budget_warning?: string | null;
}): string {
  const qp = plan.quota_plan;
  const cached = Number(plan.cached_chapters ?? plan.cached_ledgers ?? qp?.cached_chapters ?? 0);
  const totalCalls = typeof plan.calls === 'number' ? plan.calls : Number(plan.estimated_calls ?? qp?.estimated_calls ?? 0);
  if (!qp) {
    return `<p class="bk-decon-note">合计约 ${fmtCount(plan.chars_total || 0)} 字${cached > 0 ? ` · 已缓存 ${cached} 章` : ''}${plan.book_hash ? ` · ${escHtml(plan.book_hash)}` : ''}</p>`;
  }
  const pb = qp.phase_breakdown || {};
  const isLocal = Boolean(qp.is_local);
  const callsLimit = Number(qp.daily_calls_limit || 0);
  const callsUsed = Number(qp.daily_calls_used || 0);
  const limitLabel = callsLimit > 0 ? `${callsUsed} / ${callsLimit} 次` : `${callsUsed} 次（不限）`;
  return (
    `<div class="dc-quota-card">` +
    `<div class="dc-quota-top">` +
    `<span class="dc-quota-title">额度与工作量预估</span>` +
    `<span class="dc-quota-badges">` +
    `<span class="dc-quota-badge ${isLocal ? 'is-local' : 'is-cloud'}">${isLocal ? '本机免费端点' : '云端计费端点'} · ${escHtml(qp.profile || 'default')}</span>` +
    (plan.book_hash ? `<span class="dc-quota-badge">${escHtml(plan.book_hash)}</span>` : '') +
    `</span></div>` +
    `<div class="dc-quota-grid">` +
    `<div class="dc-quota-cell">总规模<b>${Number(plan.chapters || 0)} 章 · ${fmtCount(qp.chars_total ?? plan.chars_total ?? 0)} 字</b></div>` +
    `<div class="dc-quota-cell">断点缓存跳过<b>${cached} 章（零重复扣费）</b></div>` +
    `<div class="dc-quota-cell">预计 LLM 调用<b>${totalCalls} 次</b></div>` +
    `<div class="dc-quota-cell">预计耗时区间<b>${qp.estimated_minutes_min ?? 1}–${qp.estimated_minutes_max ?? 2} 分钟</b></div>` +
    `</div>` +
    `<div class="dc-quota-phases">` +
    `<span>Phase 1 抽取：<b>${Number(pb.phase1 || 0)}</b> 次</span> · ` +
    `<span>Phase 2 消歧：<b>${Number(pb.phase2 || 0)}</b> 次</span> · ` +
    `<span>Phase 3 合成：<b>${Number(pb.phase3 || 0)}</b> 次</span> · ` +
    `<span>预计 Token：入 ~<b>${fmtCount(qp.estimated_tokens_in || 0)}</b> / 出 ~<b>${fmtCount(qp.estimated_tokens_out || 0)}</b></span> · ` +
    `<span>今日已用：<b>${escHtml(limitLabel)}</b></span>` +
    `</div>` +
    (qp.reasoning_tip ? `<p class="bk-decon-note">${escHtml(qp.reasoning_tip)}</p>` : '') +
    `</div>`
  );
}

export function telemetryLine(snap: ProgressSnapshot, elapsedSec: number, baseDone: number): string {
  const m = snap.meta || {};
  const parts: string[] = [`已用 ${fmtDuration(elapsedSec)}`];
  const eta = estimateEtaSeconds(snap.done, snap.total, elapsedSec, baseDone);
  if (eta !== null) parts.push(`预计剩余 ~${fmtDuration(eta)}`);
  if (typeof m.calls === 'number') parts.push(`调用 ${m.calls} 次`);
  if (typeof m.cache_hits === 'number' && m.cache_hits > 0) parts.push(`缓存命中 ${m.cache_hits}`);
  const tokIn = Number(m.tokens_in || 0);
  const tokOut = Number(m.tokens_out || 0);
  const tokReas = Number(m.tokens_reasoning || 0);
  if (tokIn > 0 || tokOut > 0) {
    parts.push(`Token 入 ${fmtCount(tokIn)} / 出 ${fmtCount(tokOut)}${tokReas > 0 ? `（思考 ${fmtCount(tokReas)}）` : ''}`);
  } else if (Number(m.chars_in || 0) > 0 || Number(m.chars_out || 0) > 0) {
    parts.push(`字符 入 ${fmtCount(m.chars_in)} / 出 ${fmtCount(m.chars_out)}`);
  }
  return parts.join(' · ');
}

export interface ProgressPanelOpts {
  jobId: string;
  mode: string;
  bookHash?: string;
  initialProgress?: Partial<ProgressSnapshot>;
  onCancel?: () => Promise<boolean>;
  onSettled: (job: Record<string, unknown>) => void;
  onError: (err: unknown) => void;
}

export interface ProgressPanelHandle {
  destroy(): void;
}

const STEPS_BIBLE = ['P1 全文账本', 'P2 全局消歧', 'P3 四轴合成', 'P4 核验出卡'];

export function mountProgressPanel(host: HTMLElement, opts: ProgressPanelOpts): ProgressPanelHandle {
  let disposed = false;
  let settled = false;
  let baseDone = -1;
  const startedAt = Date.now();
  let snap: ProgressSnapshot = {
    done: Number(opts.initialProgress?.done || 0),
    total: Number(opts.initialProgress?.total || 0),
    stage: String(opts.initialProgress?.stage || '已提交，等待执行…'),
    meta: (opts.initialProgress?.meta as ProgressMeta) || {},
  };

  const showSteps = opts.mode === 'story_bible';
  host.innerHTML =
    `<div class="dc-prog-panel">` +
    (showSteps ? `<div class="dc-steps" id="dc-steps"></div>` : '') +
    `<div class="dc-prog-head"><span id="dc-phase">${escHtml(snap.stage)}</span><span class="dc-prog-pct" id="dc-pct">0%</span></div>` +
    `<div class="dc-prog-track is-indet" id="dc-track"><div class="dc-prog-fill" id="dc-fill" style="width:0%"></div></div>` +
    `<div class="dc-telemetry" id="dc-tele">已用 0s</div>` +
    `<div class="dc-prog-acts"><button class="btn btn-ghost" id="dc-cancel-job" type="button">取消任务</button></div>` +
    `</div>`;

  const paint = (): void => {
    if (disposed) return;
    if (baseDone < 0 && snap.total > 0) baseDone = snap.done;
    const pct = computePercent(snap.done, snap.total);
    const track = host.querySelector('#dc-track');
    const fill = host.querySelector<HTMLElement>('#dc-fill');
    const pctEl = host.querySelector('#dc-pct');
    const phaseEl = host.querySelector('#dc-phase');
    const teleEl = host.querySelector('#dc-tele');
    if (track) track.classList.toggle('is-indet', snap.total <= 0);
    if (fill) fill.style.width = `${snap.total > 0 ? pct : 0}%`;
    if (pctEl) pctEl.textContent = snap.total > 0 ? `${snap.done}/${snap.total} (${pct}%)` : '排队中';
    if (phaseEl && snap.stage) phaseEl.textContent = snap.stage;
    const elapsed = Number(snap.meta?.elapsed_s || 0) > 0 ? Number(snap.meta.elapsed_s) : (Date.now() - startedAt) / 1000;
    if (teleEl) teleEl.textContent = telemetryLine(snap, elapsed, Math.max(0, baseDone));
    const stepsHost = host.querySelector('#dc-steps');
    if (stepsHost && showSteps) {
      const curIdx = phaseIndexOf(String(snap.meta?.phase_key || snap.stage || ''));
      stepsHost.innerHTML = STEPS_BIBLE.map(
        (label, idx) => `<div class="dc-step${idx < curIdx ? ' is-done' : idx === curIdx ? ' is-active' : ''}">${escHtml(label)}</div>`,
      ).join('');
    }
  };

  const applyJobRecord = (job: Record<string, unknown>): void => {
    const p = job.progress as Record<string, unknown> | undefined;
    if (p && typeof p === 'object') {
      snap = {
        done: Number(p.done ?? snap.done),
        total: Number(p.total ?? snap.total),
        stage: String(p.stage || job.phase || snap.stage),
        meta: ((p.meta as ProgressMeta) || snap.meta || {}),
      };
      paint();
    } else if (job.phase) {
      snap.stage = String(job.phase);
      paint();
    }
  };

  const settle = (job: Record<string, unknown>): void => {
    if (settled || disposed) return;
    settled = true;
    cleanup();
    opts.onSettled(job);
  };

  const unsub = sseOn<Record<string, unknown>>('job.phase', (data) => {
    if (disposed || String(data.job_id ?? '') !== opts.jobId) return;
    applyJobRecord(data);
  });

  const pollTimer = window.setInterval(() => {
    if (disposed || settled) return;
    void getJSON<{ jobs?: Array<Record<string, unknown>> }>('/api/jobs?limit=15')
      .then((res) => {
        if (disposed || settled) return;
        const found = (res.jobs || []).find((j) => String(j.id ?? '') === opts.jobId);
        if (!found) return;
        applyJobRecord(found);
        const st = String(found.status ?? '');
        if (st === 'done' || st === 'failed' || st === 'cancelled') settle(found);
      })
      .catch(() => {});
  }, 4000);

  const tickTimer = window.setInterval(() => {
    if (!disposed && !settled) paint();
  }, 1000);

  host.querySelector('#dc-cancel-job')?.addEventListener('click', () => {
    void (async () => {
      if (opts.onCancel && !(await opts.onCancel())) return;
      const btn = host.querySelector<HTMLButtonElement>('#dc-cancel-job');
      if (btn) btn.disabled = true;
      try {
        await postJSON('/api/jobs/cancel', { id: opts.jobId, confirm: true });
      } catch {
        if (btn) btn.disabled = false;
      }
    })();
  });

  const cleanup = (): void => {
    unsub();
    window.clearInterval(pollTimer);
    window.clearInterval(tickTimer);
  };

  paint();
  void waitForJob(opts.jobId)
    .then((job) => settle(job as unknown as Record<string, unknown>))
    .catch((err) => {
      if (!settled && !disposed) {
        settled = true;
        cleanup();
        opts.onError(err);
      }
    });

  return {
    destroy: () => {
      disposed = true;
      cleanup();
    },
  };
}

export async function findActiveDeconstructJob(
  opts?: RequestOptions,
): Promise<Record<string, unknown> | null> {
  try {
    const res = await getJSON<{ jobs?: Array<Record<string, unknown>> }>('/api/jobs?limit=12', opts);
    return (
      (res.jobs || []).find((j) => {
        const kind = String(j.kind ?? '');
        const st = String(j.status ?? '');
        return (
          (kind === 'fiction_story_bible' || kind === 'fiction_deconstruct') &&
          (st === 'running' || st === 'queued')
        );
      }) || null
    );
  } catch {
    return null;
  }
}
