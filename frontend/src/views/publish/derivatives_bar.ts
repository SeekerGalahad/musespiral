/**
 * `#publish` 五载体多模态衍生品矩阵条（Phase 5B · Slice B1 / HR-02）。
 *
 * 消费 `GET /api/articles` 返回的 `article.derivatives`（essay / xhs / podcast / video / pack），
 * 展示三态（none / synced / stale），点击即可一键触发或打开对应衍生品生成流程。
 */

import { escHtml } from '../../core/dom';
import type { ArticleDerivatives, DerivativeCarrier } from './api';

interface CarrierMeta {
  key: DerivativeCarrier;
  icon: string;
  label: string;
}

export const DERIVATIVE_CARRIERS: readonly CarrierMeta[] = [
  { key: 'essay', icon: '📄', label: '长文' },
  { key: 'xhs', icon: '🖼', label: '图卡' },
  { key: 'podcast', icon: '🎙', label: '播客' },
  { key: 'video', icon: '🎬', label: '视频' },
  { key: 'pack', icon: '📦', label: '打包' },
];

export function formatCarrierDetail(
  key: DerivativeCarrier,
  info: Record<string, unknown> | undefined,
): string {
  const status = String(info?.status || 'none');
  if (status === 'none') return '未生成（点击生成）';
  const suffix = status === 'stale' ? ' · 原文已改动，建议更新' : ' · 已同步';
  if (key === 'xhs' && typeof info?.slides_n === 'number' && info.slides_n > 0) {
    return `${info.slides_n} 张图卡${suffix}`;
  }
  if ((key === 'podcast' || key === 'video') && typeof info?.duration_s === 'number' && info.duration_s > 0) {
    return `约 ${Math.round(info.duration_s)}s${suffix}`;
  }
  if (key === 'pack' && Array.isArray(info?.platforms) && info.platforms.length > 0) {
    return `${info.platforms.length} 平台 (${info.platforms.join('/')})${suffix}`;
  }
  return status === 'stale' ? '原文已改动，建议更新' : '已同步';
}

export function renderDerivativesBar(
  articlePath: string,
  derivatives?: ArticleDerivatives,
  compact = true,
): string {
  const pills = DERIVATIVE_CARRIERS.map(({ key, icon, label }) => {
    const info = derivatives?.[key] as Record<string, unknown> | undefined;
    const status = String(info?.status || 'none');
    const cls =
      status === 'synced'
        ? 'is-synced'
        : status === 'stale'
          ? 'is-stale'
          : 'is-none';
    const badge = status === 'stale' ? '⚠' : status === 'synced' ? '✓' : '';
    const title = `${label}：${formatCarrierDetail(key, info)}`;
    return `<button type="button" class="ms-deriv-pill ${cls}${compact ? ' is-compact' : ''}"
      data-deriv-carrier="${escHtml(key)}" data-deriv-path="${escHtml(articlePath)}"
      title="${escHtml(title)}">${icon}<span>${escHtml(label)}</span>${
        badge ? `<em class="ms-deriv-mark">${badge}</em>` : ''
      }</button>`;
  }).join('');

  return `<div class="ms-deriv-bar${compact ? ' is-compact' : ''}" role="group" aria-label="多模态衍生品矩阵">${pills}</div>`;
}
