/**
 * B1-3 懒加载受众反馈导入面板客户端（Wave 5 B6-3 → `#insight` 选题雷达）。
 *
 * 按需动态导入，绝不进入首屏 `dist/app.js`。
 */

import { postJSON, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';

export interface FeedbackImportRequest {
  text?: string;
  file?: string;
  format?: 'auto' | 'text' | 'json' | 'csv';
  platform?: string;
  use_ai?: boolean;
  persist?: boolean;
}

export interface FeedbackInsightItem {
  topic?: string;
  kind?: string;
  count?: number;
  score?: number;
  platform?: string;
  sample_quotes?: string[];
  high_intent?: boolean;
}

export interface FeedbackImportPayload {
  ok: boolean;
  mode?: string;
  platform?: string;
  total_raw?: number;
  filtered_noise?: number;
  kept_comments?: number;
  insights?: FeedbackInsightItem[];
  persisted?: { added?: number; skipped?: number; material_ids?: string[] };
  [key: string]: unknown;
}

/** POST /api/feedback/import {confirm:true, text?, file?, format?, platform?, use_ai?, persist?} */
export function importAudienceFeedback(
  payload: FeedbackImportRequest,
  opts?: RequestOptions,
): Promise<FeedbackImportPayload> {
  return postJSON<FeedbackImportPayload>(
    '/api/feedback/import',
    { confirm: true, ...payload },
    opts,
  );
}

/**
 * 在 `#insight` 的 `#radar-feedback-panel` 挂载受众评论/弹幕导入雷达面板。
 */
export function mountFeedbackPanel(
  host: HTMLElement | null,
  opts: { onImported?: (res: FeedbackImportPayload) => void } = {},
): void {
  if (!host) return;
  if (host.dataset.fbMounted === '1') return;
  host.dataset.fbMounted = '1';

  host.innerHTML = `
    <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line)">
      <div class="action-row" style="margin-bottom:8px">
        <select class="input" id="fb-format" aria-label="输入格式" style="width:auto">
          <option value="auto">自动识别 (text/json/csv)</option>
          <option value="text">纯文本/弹幕</option>
          <option value="json">JSON</option>
          <option value="csv">CSV</option>
        </select>
        <input class="input" id="fb-platform" value="bilibili" placeholder="平台 (bilibili/wechat/xhs)" aria-label="来源平台" style="width:140px">
        <label class="field" style="margin:0"><input type="checkbox" id="fb-ai">AI 聚类</label>
        <label class="field" style="margin:0"><input type="checkbox" id="fb-persist" checked>写入素材库</label>
        <button class="btn btn-primary" id="fb-submit" type="button" style="margin-left:auto">提取痛点并导入</button>
      </div>
      <textarea class="input" id="fb-text" rows="4" placeholder="粘贴评论区或 B 站弹幕（每行一条，或 JSON/CSV）…" style="width:100%"></textarea>
      <div id="fb-result" style="margin-top:8px"></div>
    </div>
  `;

  const submitBtn = host.querySelector<HTMLButtonElement>('#fb-submit');
  const textEl = host.querySelector<HTMLTextAreaElement>('#fb-text');
  const fmtEl = host.querySelector<HTMLSelectElement>('#fb-format');
  const platEl = host.querySelector<HTMLInputElement>('#fb-platform');
  const aiEl = host.querySelector<HTMLInputElement>('#fb-ai');
  const persistEl = host.querySelector<HTMLInputElement>('#fb-persist');
  const resEl = host.querySelector<HTMLElement>('#fb-result');

  if (submitBtn) {
    submitBtn.onclick = async () => {
      const text = textEl?.value.trim() || '';
      if (!text) {
        showToast('请先粘贴评论或弹幕内容', 'err');
        textEl?.focus();
        return;
      }
      submitBtn.disabled = true;
      try {
        const res = await importAudienceFeedback({
          text,
          format: (fmtEl?.value as FeedbackImportRequest['format']) || 'auto',
          platform: platEl?.value.trim() || 'generic',
          use_ai: Boolean(aiEl?.checked),
          persist: persistEl ? persistEl.checked : true,
        });
        const insights = Array.isArray(res.insights) ? res.insights : [];
        const added = res.persisted?.added ?? 0;
        if (resEl) {
          resEl.innerHTML =
            `<p class="action-hint">解析 ${res.total_raw ?? 0} 条，过滤噪声 ${res.filtered_noise ?? 0} 条，提取 ${insights.length} 个高频痛点${added ? `（已入库 ${added} 条）` : ''}。</p>` +
            insights
              .map(
                (ins) => `<div class="radar-row">
                  <span class="badge">${escHtml(ins.kind || 'question')}</span>
                  <span>${escHtml(ins.topic || '')}</span>
                  <span class="muted">×${ins.count ?? 1} · 分值 ${ins.score ?? 0}</span>
                </div>`,
              )
              .join('');
        }
        showToast(`已提取 ${insights.length} 个受众痛点`, 'ok');
        opts.onImported?.(res);
      } catch (err) {
        showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        submitBtn.disabled = false;
      }
    };
  }
}
