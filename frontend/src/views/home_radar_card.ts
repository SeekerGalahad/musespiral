/**
 * `#home` 通用「今日简报」可视化飞轮卡片（v1.3 E1 + v1.4 F2 + v1.5 Wave 3，独立懒加载 chunk，app.js +0 B）。
 *
 * 复用：
 * - `GET /api/radar/dates?limit=14&source_id=`（只读可用历史简报日期清单 + 多简报源清单）
 * - `GET /api/radar/preview?limit=15&date=&source_id=`（只读预览，零落盘，切换日期/源走 AbortController 防竞态）
 * - `GET /api/style-dna`（可选 Style DNA 下拉）
 * - `POST /api/radar/import`（confirm:true，支持全选或勾选子集幂等导入）
 * - `POST /api/radar/draft`（confirm:true，卡片级单飞锁 + 跳转防重击 + 计时提示）
 */

import { formatErrorMessage } from '../core/error_map';

interface RadarItem {
  material_id: string;
  tier: string;
  title: string;
  url?: string;
  source?: string;
  category?: string;
  summary?: string;
  uri: string;
  already_imported: boolean;
}

interface RadarDateEntry {
  date: string;
  source_file: string;
}

interface BriefSourceEntry {
  id: string;
  label: string;
  active?: boolean;
}

interface RadarDatesResp {
  ok: boolean;
  available?: boolean;
  source_id?: string | null;
  source_label?: string | null;
  sources?: BriefSourceEntry[];
  dates?: RadarDateEntry[];
}

interface RadarPreviewResp {
  ok: boolean;
  available?: boolean;
  reason?: string;
  date?: string;
  source_file?: string;
  source_id?: string | null;
  source_label?: string | null;
  selected?: number;
  already_imported?: number;
  would_import?: number;
  items?: RadarItem[];
}

interface StyleDnaItem {
  id: string;
  name: string;
}

function esc(v: unknown): string {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showToast(msg: string, kind: 'ok' | 'err' | 'info' = 'info'): void {
  const g = globalThis as unknown as { toast?: (m: string, k?: string) => void };
  if (typeof g.toast === 'function') g.toast(msg, kind);
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { Accept: 'application/json', ...(init?.body ? { 'Content-Type': 'application/json' } : {}) },
    ...init,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(formatErrorMessage(data?.error || data?.message || `HTTP ${res.status}`, '简报请求失败'));
  }
  return data as T;
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && String(v).trim() !== '') q.set(k, String(v));
  }
  return q.toString();
}

function renderEmptyGuideHtml(reason?: string): string {
  return `
    <div data-brief-empty-guide style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;padding:12px 14px;border:1px dashed var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0)">
      <div style="display:flex;flex-direction:column;gap:4px;min-width:0;flex:1">
        <strong style="font-size:14px">今日简报 · 尚未接入简报目录</strong>
        <span class="muted" style="font-size:12px">${esc(reason || '接入本地 Markdown 简报目录（如 Obsidian Daily Notes、RSS 摘要或资讯雷达），即可在此一键入池或起稿。')}</span>
      </div>
      <a href="#sources?add=digest_dir" class="btn btn-sm" data-brief-setup style="min-height:28px;text-decoration:none">前往配置简报目录</a>
    </div>
  `;
}

export async function mountHomeRadarCard(
  host: HTMLElement,
  opts: { onUpdated?: () => void } = {},
): Promise<void> {
  host.innerHTML = '<div class="muted" style="font-size:13px;padding:8px 0">正在加载今日简报…</div>';
  let preview: RadarPreviewResp;
  let dnaItems: StyleDnaItem[] = [];
  let defaultDnaId = '';
  let dateEntries: RadarDateEntry[] = [];
  let briefSources: BriefSourceEntry[] = [];
  let currentSourceId = '';

  try {
    const [pRes, dRes, datesRes] = await Promise.all([
      fetchJson<RadarPreviewResp>('/api/radar/preview?limit=15'),
      fetchJson<{ items?: StyleDnaItem[]; default_id?: string }>('/api/style-dna').catch(() => ({ items: [], default_id: '' })),
      fetchJson<RadarDatesResp>('/api/radar/dates?limit=14').catch(
        (): RadarDatesResp => ({ ok: true, dates: [], sources: [], source_id: null }),
      ),
    ]);
    preview = pRes;
    dnaItems = Array.isArray(dRes.items) ? dRes.items : [];
    defaultDnaId = String(dRes.default_id || '');
    dateEntries = Array.isArray(datesRes.dates) ? datesRes.dates : [];
    briefSources = Array.isArray(datesRes.sources) ? datesRes.sources : [];
    currentSourceId = String(
      preview.source_id ||
        datesRes.source_id ||
        briefSources.find((s) => s.active)?.id ||
        '',
    );
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    host.innerHTML = `<div class="muted" style="font-size:13px;padding:6px 0">今日简报暂不可用：${esc(msg)}</div>`;
    return;
  }

  if (!preview.available) {
    host.innerHTML = renderEmptyGuideHtml(preview.reason);
    return;
  }

  if (!Array.isArray(preview.items) || !preview.items.length) {
    if (briefSources.length < 2 && dateEntries.length < 2) {
      host.innerHTML = renderEmptyGuideHtml(preview.reason || '当前简报目录尚无可用条目。');
      return;
    }
  }

  let items: RadarItem[] = Array.isArray(preview.items) ? preview.items : [];
  let currentDate = String(preview.date || '');
  let pendingDate: string | null = null;
  let pendingSourceId: string | null = null;
  let expanded = false;
  let useAi = false;
  let loadingDate = false;
  let previewAbort: AbortController | null = null;
  let inFlightUri: string | null = null;
  let inFlightAi = false;
  let draftElapsedS = 0;
  let draftTimer: ReturnType<typeof setInterval> | null = null;
  let navFallbackTimer: ReturnType<typeof setTimeout> | null = null;

  const stopDraftTimer = (): void => {
    if (draftTimer !== null) {
      clearInterval(draftTimer);
      draftTimer = null;
    }
  };

  const stopNavFallback = (): void => {
    if (navFallbackTimer !== null) {
      clearTimeout(navFallbackTimer);
      navFallbackTimer = null;
    }
  };

  const render = (): void => {
    const visible = expanded ? items : items.slice(0, 6);
    const busy = Boolean(inFlightUri);
    const activeDate = pendingDate || currentDate;
    const activeSource = pendingSourceId !== null ? pendingSourceId : currentSourceId;
    const sourceLabel = String(
      preview.source_label ||
        briefSources.find((s) => s.id === activeSource)?.label ||
        '',
    ).trim();
    const headingText = sourceLabel ? `今日简报 · ${sourceLabel}` : '今日简报';

    const sourceControlHtml = briefSources.length >= 2
      ? `<select data-brief-source aria-label="选择简报来源"${busy ? ' disabled' : ''} style="min-height:28px;padding:2px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);color:var(--ink-1);font-size:12px">
           ${briefSources.map((s) => `<option value="${esc(s.id)}"${s.id === activeSource ? ' selected' : ''}>${esc(s.label || s.id)}</option>`).join('')}
         </select>`
      : '';

    const dateControlHtml = dateEntries.length >= 2
      ? `<select data-radar-date aria-label="选择简报日期"${busy ? ' disabled' : ''} style="min-height:28px;padding:2px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);color:var(--ink-1);font-size:12px">
           ${dateEntries.map((d) => `<option value="${esc(d.date)}"${d.date === activeDate ? ' selected' : ''}>${esc(d.date)}</option>`).join('')}
         </select>`
      : (activeDate ? `<span class="badge">${esc(activeDate)}</span>` : '');

    const dnaSelectHtml = dnaItems.length
      ? `<label style="display:inline-flex;align-items:center;gap:6px;font-size:12px">
           <span class="muted">风格基因</span>
           <select data-radar-dna${busy ? ' disabled' : ''} style="min-height:28px;padding:2px 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);color:var(--ink-1);font-size:12px">
             ${dnaItems.map((d) => `<option value="${esc(d.id)}"${d.id === defaultDnaId ? ' selected' : ''}>${esc(d.name || d.id)}</option>`).join('')}
           </select>
         </label>`
      : '';

    const aiToggleHtml = `
      <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;min-height:28px;padding:0 8px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0);cursor:pointer;user-select:none" title="勾选后调用已配置 AI 模型结合风格基因与写作约束成稿；不勾选则秒出结构化骨架">
        <input type="checkbox" data-radar-use-ai${useAi ? ' checked' : ''}${busy ? ' disabled' : ''} style="min-width:15px;min-height:15px;margin:0" />
        <span>AI 成稿</span>
      </label>
    `;

    const statusBannerHtml = busy
      ? `<div data-radar-draft-status class="muted" style="font-size:12px;margin-bottom:8px;padding:6px 10px;border:1px dashed var(--line-1);border-radius:var(--radius-btn)">${inFlightAi ? `AI 起稿中（已耗时 ${draftElapsedS}s），请勿重复点击` : `骨架起稿中（已耗时 ${draftElapsedS}s）…`}</div>`
      : loadingDate
        ? '<div class="muted" style="font-size:12px;margin-bottom:8px">正在切换简报…</div>'
        : '';

    const listBodyHtml = visible.length
      ? visible.map((it) => {
          const isThis = inFlightUri === it.uri;
          const btnLabel = isThis
            ? (inFlightAi ? `AI 起稿中（${draftElapsedS}s）` : '起稿中…')
            : '一键起稿';
          const tierLabel = it.tier === 'synthesis' ? '综述' : it.tier === 'digest' ? '简报' : it.tier;
          return `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:9px 10px;border:1px solid var(--line-1);border-radius:var(--radius-btn);background:var(--paper-0)">
            <label style="display:flex;align-items:flex-start;gap:8px;min-width:0;flex:1;cursor:pointer">
              <input type="checkbox" data-radar-uri="${esc(it.uri)}"${it.already_imported ? '' : ' checked'}${busy ? ' disabled' : ''} style="min-width:16px;min-height:16px;margin-top:3px;flex:none" />
              <span class="badge ${it.tier === 'synthesis' ? 'reviewed' : 'draft'}" style="flex:none;margin-top:1px">${esc(tierLabel)}</span>
              <span style="min-width:0;flex:1;display:flex;flex-direction:column;gap:2px">
                <span style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.4;word-break:break-word;font-weight:500" title="${esc(it.title)}">${esc(it.title)}</span>
                ${it.category ? `<span class="muted" style="font-size:12px">${esc(it.category)}</span>` : ''}
              </span>
            </label>
            <div style="display:flex;align-items:center;gap:8px;flex:none">
              <span class="muted" style="font-size:12px">${it.already_imported ? '已入池' : '未入池'}</span>
              <button class="btn btn-sm" type="button" data-radar-draft-uri="${esc(it.uri)}"${busy ? ' disabled' : ''} style="min-height:28px">${btnLabel}</button>
            </div>
          </div>`;
        }).join('')
      : `<div class="muted" style="font-size:13px;padding:8px 0">${esc(preview.reason || '该日期暂无简报条目。')}</div>`;

    host.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:10px">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <h3 class="action-title" style="margin:0">${esc(headingText)}</h3>
          ${sourceControlHtml}
          ${dateControlHtml}
          <span class="muted" style="font-size:12px">共 ${items.length} 条 · 已入池 ${preview.already_imported ?? 0} · 待导入 ${preview.would_import ?? 0}</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          ${dnaSelectHtml}
          ${aiToggleHtml}
          <button class="btn btn-sm" type="button" data-radar-import="selected"${busy || !items.length ? ' disabled' : ''} style="min-height:28px">导入所选</button>
          <button class="btn btn-primary btn-sm" type="button" data-radar-import="all"${busy || !items.length ? ' disabled' : ''} style="min-height:28px">全部入池</button>
        </div>
      </div>
      ${statusBannerHtml}
      <div style="display:flex;flex-direction:column;gap:8px">
        ${listBodyHtml}
      </div>
      ${items.length > 6 ? `<div style="margin-top:8px"><button class="btn btn-ghost btn-sm" type="button" data-radar-toggle style="min-height:28px">${expanded ? '收起列表' : `展开全部 ${items.length} 条`}</button></div>` : ''}
    `;
  };

  render();

  if (host.dataset.radarBound === '1') return;
  host.dataset.radarBound = '1';

  host.addEventListener('change', async (e) => {
    const target = e.target as HTMLInputElement | HTMLSelectElement | null;
    if (!target) return;
    if (target.matches('[data-radar-use-ai]')) {
      useAi = Boolean((target as HTMLInputElement).checked);
      return;
    }

    if (target.matches('[data-brief-source]')) {
      if (inFlightUri) return;
      const nextSource = String((target as HTMLSelectElement).value || '').trim();
      if (!nextSource || nextSource === currentSourceId) return;
      if (previewAbort) previewAbort.abort();
      const ctrl = new AbortController();
      previewAbort = ctrl;
      pendingSourceId = nextSource;
      pendingDate = null;
      loadingDate = true;
      render();
      try {
        const [nextDates, nextPreview] = await Promise.all([
          fetchJson<RadarDatesResp>(`/api/radar/dates?${buildQuery({ limit: 14, source_id: nextSource })}`, { signal: ctrl.signal }),
          fetchJson<RadarPreviewResp>(`/api/radar/preview?${buildQuery({ limit: 15, source_id: nextSource })}`, { signal: ctrl.signal }),
        ]);
        if (previewAbort !== ctrl) return;
        currentSourceId = nextSource;
        dateEntries = Array.isArray(nextDates.dates) ? nextDates.dates : [];
        if (Array.isArray(nextDates.sources) && nextDates.sources.length) {
          briefSources = nextDates.sources;
        }
        preview = nextPreview;
        items = Array.isArray(nextPreview.items) ? nextPreview.items : [];
        currentDate = String(nextPreview.date || dateEntries[0]?.date || '');
        expanded = false;
      } catch (err) {
        if ((err as { name?: string })?.name === 'AbortError') return;
        showToast(err instanceof Error ? err.message : String(err), 'err');
      } finally {
        if (previewAbort === ctrl) {
          previewAbort = null;
          pendingSourceId = null;
          loadingDate = false;
          render();
        }
      }
      return;
    }

    if (target.matches('[data-radar-date]')) {
      if (inFlightUri) return;
      const nextDate = String((target as HTMLSelectElement).value || '').trim();
      if (!nextDate || nextDate === (pendingDate || currentDate)) return;
      if (previewAbort) previewAbort.abort();
      const ctrl = new AbortController();
      previewAbort = ctrl;
      pendingDate = nextDate;
      loadingDate = true;
      render();
      try {
        const nextPreview = await fetchJson<RadarPreviewResp>(
          `/api/radar/preview?${buildQuery({ date: nextDate, limit: 15, source_id: currentSourceId || undefined })}`,
          { signal: ctrl.signal },
        );
        if (previewAbort !== ctrl) return;
        preview = nextPreview;
        items = Array.isArray(nextPreview.items) ? nextPreview.items : [];
        currentDate = String(nextPreview.date || nextDate);
        expanded = false;
      } catch (err) {
        if ((err as { name?: string })?.name === 'AbortError') return;
        showToast(err instanceof Error ? err.message : String(err), 'err');
      } finally {
        if (previewAbort === ctrl) {
          previewAbort = null;
          pendingDate = null;
          loadingDate = false;
          render();
        }
      }
    }
  });

  host.addEventListener('click', async (e) => {
    const target = e.target as HTMLElement | null;
    if (!target) return;

    if (target.closest('[data-radar-toggle]')) {
      expanded = !expanded;
      render();
      return;
    }

    const importBtn = target.closest('[data-radar-import]') as HTMLButtonElement | null;
    if (importBtn) {
      if (inFlightUri) return;
      const mode = importBtn.getAttribute('data-radar-import');
      const checkedUris = Array.from(host.querySelectorAll<HTMLInputElement>('input[data-radar-uri]:checked'))
        .map((el) => el.getAttribute('data-radar-uri') || '')
        .filter(Boolean);
      if (mode === 'selected' && !checkedUris.length) {
        showToast('请至少勾选一条简报条目', 'err');
        return;
      }
      importBtn.disabled = true;
      try {
        const res = await fetchJson<{ imported?: number; skipped_dup?: number }>('/api/radar/import', {
          method: 'POST',
          body: JSON.stringify({
            confirm: true,
            date: currentDate || undefined,
            source_id: currentSourceId || undefined,
            uris: mode === 'selected' ? checkedUris : undefined,
          }),
        });
        showToast(`已导入 ${res.imported ?? 0} 条素材（去重跳过 ${res.skipped_dup ?? 0} 条）`, 'ok');
        if (opts.onUpdated) opts.onUpdated();
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), 'err');
      } finally {
        importBtn.disabled = false;
      }
      return;
    }

    const draftBtn = target.closest('[data-radar-draft-uri]') as HTMLButtonElement | null;
    if (draftBtn) {
      if (inFlightUri) return;
      const uri = draftBtn.getAttribute('data-radar-draft-uri') || '';
      if (!uri) return;
      const dnaSelect = host.querySelector<HTMLSelectElement>('[data-radar-dna]');
      const styleDnaId = dnaSelect?.value || defaultDnaId || undefined;
      const aiCheckbox = host.querySelector<HTMLInputElement>('[data-radar-use-ai]');
      const wantAi = aiCheckbox ? Boolean(aiCheckbox.checked) : useAi;
      inFlightUri = uri;
      inFlightAi = wantAi;
      draftElapsedS = 0;
      render();
      stopDraftTimer();
      draftTimer = setInterval(() => {
        draftElapsedS += 1;
        render();
      }, 1000);
      let navigated = false;
      try {
        const res = await fetchJson<{ article_path?: string; title?: string; used_ai?: boolean }>('/api/radar/draft', {
          method: 'POST',
          body: JSON.stringify({
            confirm: true,
            date: currentDate || undefined,
            source_id: currentSourceId || undefined,
            uri,
            style_dna_id: styleDnaId,
            use_ai: wantAi,
          }),
        });
        const label = res.used_ai ? 'AI 草稿' : '骨架草稿';
        showToast(`已生成${label}：${res.title || res.article_path || ''}`, 'ok');
        if (res.article_path) {
          navigated = true;
          stopDraftTimer();
          window.location.hash = `#article?path=${encodeURIComponent(res.article_path)}&tab=edit`;
          stopNavFallback();
          navFallbackTimer = setTimeout(() => {
            navFallbackTimer = null;
            inFlightUri = null;
            inFlightAi = false;
            draftElapsedS = 0;
            render();
          }, 5000);
        } else if (opts.onUpdated) {
          opts.onUpdated();
        }
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), 'err');
      } finally {
        stopDraftTimer();
        if (!navigated) {
          inFlightUri = null;
          inFlightAi = false;
          draftElapsedS = 0;
          render();
        }
      }
    }
  });
}
