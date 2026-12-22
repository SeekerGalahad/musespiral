/**
 * P1-2 素材空闲预加工前端面（懒加载 chunk，由 material_books_panel 动态 import）。
 *
 * - 顶栏「✨ 预加工未整理素材」按钮：确认后 POST /api/materials/enrich
 *   （confirm:true，仅候选 sidecar，绝不直改素材）；job 轮询绑定视图生命周期，
 *   离开 #material 由 destroy 取消。
 * - 详情抽屉打开时 GET /api/materials/enrich?ids=<id> 渲染候选摘要卡与虚线
 *   「AI 建议标签」芯片；点芯片 + 已有 ∪ {tag} → 既有 POST /api/materials/triage
 *   正式采纳（per-tag 忙态锁防连点）。当前 triage.tags 由宿主 callback 读取。
 */
import { getJSON, postJSON, waitForJob, isAbortError } from '../core/api';
import { askDialogConfirm } from '../core/dialogs';
import { escHtml, showToast } from '../core/dom';
import './material_enrich_badge.css';

export interface EnrichCandidate {
  material_id?: string;
  ai_summary?: string;
  suggested_tags?: string[];
  key_points?: string[];
  enriched_at?: string;
}

export interface EnrichBadgeDeps {
  /** 当前详情素材 id（抽屉未开 → null）。 */
  currentMaterialId: () => string | null;
  /** 当前 triage.tags（采纳时并集用）。 */
  currentTags: () => string[];
  /** 采纳成功后宿主刷新（如重绘抽屉）。 */
  onAdopted?: (materialId: string, tags: string[]) => void;
  fetchImpl?: (path: string, signal?: AbortSignal) => Promise<unknown>;
  postImpl?: (path: string, body: unknown, signal?: AbortSignal) => Promise<unknown>;
  waitImpl?: (jobId: string) => Promise<Record<string, unknown>>;
}

export interface EnrichBadgeHandle { refresh: () => void; destroy: () => void }

/** 采纳载荷构造（纯函数）：现有标签 ∪ {tag} 保序去重。 */
export function adoptTagsPayload(mid: string, currentTags: string[], tag: string): Record<string, unknown> {
  const tags = [...new Set([...(currentTags ?? []), tag].map((t) => String(t).trim()).filter(Boolean))];
  return { confirm: true, id: mid, tags };
}

/** 批量读路径（纯函数）。 */
export function enrichReadPath(ids: string[]): string {
  return `/api/materials/enrich?ids=${ids.map(encodeURIComponent).join(',')}`;
}

interface ClassicShellState {
  mdrawer?: string;
  mdrawerData?: { material?: { id?: string; triage?: { tags?: string[] } } };
}

let classicShellMounted = false;

/** 经典壳挂载入口（`#material` 视图，panel 动态 import 后调用）：
 *  幂等；`#mat-dens` 与 `#mat-drawer-body` 都就绪才挂，未就绪返回等待下次调用。 */
export function mountMaterialEnrichBadgeFromClassicShell(): void {
  if (classicShellMounted) return;
  const dens = document.getElementById('mat-dens');
  const drawer = document.getElementById('mat-drawer-body');
  if (!dens || !drawer) return;
  classicShellMounted = true;
  const st = (): ClassicShellState =>
    ((window as unknown as { state?: ClassicShellState }).state ?? {});
  mountMaterialEnrichBadge(dens, drawer, {
    currentMaterialId: () => {
      const s = st();
      return s.mdrawerData?.material?.id ?? s.mdrawer ?? null;
    },
    currentTags: () => {
      const m = st().mdrawerData?.material ?? {};
      return (m.triage?.tags ?? []).slice();
    },
    onAdopted: () => undefined,
  });
}

export function mountMaterialEnrichBadge(
  toolbarHost: HTMLElement,
  drawerHost: HTMLElement | null,
  deps: EnrichBadgeDeps,
): EnrichBadgeHandle {
  const ctrl = new AbortController();
  let destroyed = false;
  let jobInFlight = false;
  const busyTags = new Set<string>();

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'btn';
  btn.id = 'mat-enrich-run';
  btn.textContent = '✨ 预加工未整理素材';
  btn.title = '对未整理素材做候选预加工（摘要/建议标签/要点），结果只存候选区，采纳才写素材';
  toolbarHost.appendChild(btn);

  const runBatch = async (): Promise<void> => {
    if (jobInFlight || destroyed) return;
    const ok = await askDialogConfirm({
      title: '预加工未整理素材',
      message: '将按已配置的任务路由批量生成候选摘要与建议标签（单批上限 20 条），结果仅存候选区，不会直接修改素材；点建议标签「+」采纳后才正式写入。',
      confirmText: '开始预加工',
    });
    if (!ok) return;
    jobInFlight = true;
    btn.disabled = true;
    try {
      const post = deps.postImpl ?? ((p: string, b: unknown) => postJSON(p, b as Record<string, unknown>, { signal: ctrl.signal }));
      const res = (await post('/api/materials/enrich', { confirm: true, unprocessed: true, limit: 20 })) as { job_id?: string };
      const jobId = String(res?.job_id ?? '');
      if (!jobId) { showToast('预加工未返回任务 id', 'err'); return; }
      const wait = deps.waitImpl ?? waitForJob;
      const job = await wait(jobId);
      if (destroyed) return;
      if (String(job.status ?? '') === 'failed') {
        showToast(`预加工失败：${String(job.error ?? '未知错误')}`, 'err');
        return;
      }
      const r = (job.result ?? {}) as { processed?: number; skipped_cached?: number };
      showToast(`预加工完成：新增 ${r.processed ?? 0} 条，缓存跳过 ${r.skipped_cached ?? 0} 条（候选已存，抽屉打开可见）`, 'ok');
      void refreshDrawer();
    } catch (err) {
      if (!isAbortError(err)) showToast(`预加工失败：${(err as Error).message}`, 'err');
    } finally {
      jobInFlight = false;
      btn.disabled = false;
    }
  };
  btn.addEventListener('click', () => void runBatch());

  const clearDrawer = (): void => {
    drawerHost?.querySelector('[data-enrich-card]')?.remove();
  };

  const refreshDrawer = async (): Promise<void> => {
    if (!drawerHost || destroyed) return;
    const mid = deps.currentMaterialId();
    clearDrawer();
    if (!mid) return;
    try {
      const fetchFn = deps.fetchImpl ?? ((p: string) => getJSON(p, { signal: ctrl.signal }));
      const res = (await fetchFn(enrichReadPath([mid]))) as { items?: Record<string, EnrichCandidate> };
      if (destroyed) return;
      const cand = res?.items?.[mid];
      if (!cand) return;
      const card = document.createElement('div');
      card.className = 'enrich-card';
      card.dataset.enrichCard = '1';
      const points = (cand.key_points ?? []).map((p) => `<li>${escHtml(p)}</li>`).join('');
      const chips = (cand.suggested_tags ?? []).map((t) =>
        `<button type="button" class="enrich-chip" data-enrich-tag="${escHtml(t)}" data-enrich-mid="${escHtml(mid)}">+ ${escHtml(t)}</button>`).join('');
      card.innerHTML =
        `<div class="enrich-title">AI 预加工候选（未采纳）</div>` +
        (cand.ai_summary ? `<p class="enrich-summary">${escHtml(cand.ai_summary)}</p>` : '') +
        (points ? `<ul class="enrich-points">${points}</ul>` : '') +
        (chips ? `<div class="enrich-tags">${chips}</div><p class="action-hint">虚线标签为 AI 建议，点「+」采纳写入分诊标签。</p>` : '');
      drawerHost.appendChild(card);
    } catch (err) {
      if (!isAbortError(err)) clearDrawer();
    }
  };

  const onDrawerClick = async (ev: Event): Promise<void> => {
    const t = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-enrich-tag]');
    if (!t || !drawerHost?.contains(t)) return;
    const mid = t.dataset.enrichMid ?? '';
    const tag = t.dataset.enrichTag ?? '';
    if (!mid || !tag || busyTags.has(tag)) return;
    busyTags.add(tag);
    t.setAttribute('disabled', '');
    try {
      const post = deps.postImpl ?? ((p: string, b: unknown) => postJSON(p, b as Record<string, unknown>, { signal: ctrl.signal }));
      const payload = adoptTagsPayload(mid, deps.currentTags(), tag);
      await post('/api/materials/triage', payload);
      showToast(`已采纳标签：${tag}`, 'ok');
      deps.onAdopted?.(mid, payload.tags as string[]);
    } catch (err) {
      if (!isAbortError(err)) showToast(`采纳失败：${(err as Error).message}`, 'err');
    } finally {
      busyTags.delete(tag);
      t.removeAttribute('disabled');
    }
  };
  drawerHost?.addEventListener('click', onDrawerClick);

  const mo = drawerHost ? new MutationObserver(() => void refreshDrawer()) : null;
  const drawerEl = drawerHost?.closest('#mat-drawer') as HTMLElement | null;
  if (mo && drawerEl) mo.observe(drawerEl, { attributes: true, attributeFilter: ['hidden'] });

  return {
    refresh: () => void refreshDrawer(),
    destroy: () => {
      destroyed = true;
      ctrl.abort();
      btn.removeEventListener('click', () => undefined);
      btn.remove();
      drawerHost?.removeEventListener('click', onDrawerClick);
      mo?.disconnect();
      clearDrawer();
    },
  };
}
