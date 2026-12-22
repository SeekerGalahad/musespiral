/**
 * `#plugin-run` 产物回流、AI 裁决与转写逐段编辑纯渲染模块（Wave 3 拆出）。
 */

import { escHtml } from '../../core/dom';
import type { PipelineRangeItem, PipelineSegmentItem } from './api';
import { findDupSegIndices, fmtPair, fmtSec, isLowConfSeg, summarizeRangeVerdicts } from './store';

export function verdictBadgeHtml(st: string, draftText = 'AI 建议'): string {
  if (st === 'draft') {
    return `<span class="badge warn" title="AI 建议：可用但未经人工确认">${escHtml(draftText)}</span>`;
  }
  if (st === 'discarded') {
    return '<span class="badge archived" title="已弃用：人工否定，下游跳过">已弃用</span>';
  }
  return '';
}

export function renderRegenBarHtml(
  step: 'ks' | 'aw',
  regenOpen: '' | 'ks' | 'aw',
  regenBusy: boolean,
): string {
  if (regenOpen !== step) return '';
  const what = step === 'ks' ? '切片' : '成稿';
  return `<div class="ms-pr2-regen-bar">
      <span class="badge warn">🔄 重新生成${what}</span>
      <input class="input" style="flex:1;min-width:160px" placeholder="改进要求（可留空，如「更简洁」）" data-pr-regen-in />
      <button class="btn btn-sm btn-primary" type="button" data-pr-regen-go="${step}" ${regenBusy ? 'disabled' : ''}>重新生成</button>
      <button class="btn btn-sm" type="button" data-pr-regen-cancel>取消</button>
    </div>`;
}

export interface VerdictOutputsState {
  status: string;
  artifacts: Array<string | { name?: string; path?: string }>;
  hasArticle: boolean;
  awStatus: string;
  regenOpen: '' | 'ks' | 'aw';
  regenBusy: boolean;
}

export function renderOutputsHtml(st: VerdictOutputsState): string {
  const { status, artifacts, hasArticle, awStatus, regenOpen, regenBusy } = st;
  if (status !== 'done') {
    return `<p class="action-hint">${status === 'failed' ? '运行失败，请查看左侧日志定位环节。' : '运行完成后，产物会在这里展示并支持一键存入素材库或创作篮。'}</p>`;
  }

  const artNames = artifacts
    .map((a) => (typeof a === 'string' ? a : a.name || a.path || ''))
    .filter(Boolean);
  const artBadges = artNames.length
    ? artNames
        .slice(0, 6)
        .map((name) => {
          const short = name.split('/').pop() || name;
          return `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                <span class="badge pass" title="${escHtml(name)}">${escHtml(short)}</span>
                <button class="btn btn-sm" type="button" data-pr-save-art="${escHtml(name)}">📥 存素材库</button>
                <button class="btn btn-sm" type="button" data-pr-tray-art="${escHtml(name)}">🧺 入创作篮</button>
              </div>`;
        })
        .join('')
    : '<span class="action-hint">无登记产物</span>';

  const awHtml = hasArticle
    ? `<div class="ms-pr2-rng-row" style="margin-top:8px">
            <strong>成稿</strong>
            ${verdictBadgeHtml(awStatus, 'AI 建议稿')}
            <span class="ms-pr2-ops">
              ${awStatus ? `<button class="btn btn-sm" type="button" data-pr-regen-open="aw" ${regenBusy ? 'disabled' : ''}>🔄</button>` : ''}
              ${awStatus && awStatus !== 'adopted' ? '<button class="btn btn-sm" type="button" data-pr-adj="adopt:aw">采纳</button>' : ''}
              ${awStatus && awStatus !== 'discarded' ? '<button class="btn btn-sm" type="button" data-pr-adj="discard:aw">弃用</button>' : ''}
            </span>
          </div>${renderRegenBarHtml('aw', regenOpen, regenBusy)}`
    : '';

  return `<div style="display:flex;flex-direction:column;gap:8px">${artBadges}${awHtml}</div>`;
}

export interface SegmentsSectionState {
  hasSegs: boolean;
  hasArticle: boolean;
  segs: PipelineSegmentItem[] | null;
  ranges: PipelineRangeItem[] | null;
  edits: Record<number, string>;
  editIdx: number;
  rngDel: Record<number, boolean>;
  rngAdd: Record<number, PipelineRangeItem>;
  regenOpen: '' | 'ks' | 'aw';
  regenBusy: boolean;
}

export function renderSegmentsSectionHtml(st: SegmentsSectionState): string {
  const { hasSegs, hasArticle, segs, ranges, edits, editIdx, rngDel, rngAdd, regenOpen, regenBusy } = st;
  if (!hasSegs || segs == null) return '';

  const { any: anyRangeVerdict, draftCount } = summarizeRangeVerdicts(ranges);
  const rngTitleBadge = anyRangeVerdict
    ? draftCount > 0
      ? `<span class="badge warn">AI 建议 ${draftCount} 段</span>`
      : '<span class="badge pass">已全部裁决</span>'
    : '';

  const rngRows = (ranges ?? [])
    .map((r, i) => {
      if (rngDel[i]) return '';
      return `<div class="ms-pr2-rng-row">
            <span class="ms-pr2-ts">${fmtPair(r.start, r.end)}</span>
            ${r.label ? `<span style="flex:1">${escHtml(r.label)}</span>` : ''}
            ${verdictBadgeHtml(r.status || '')}
            <span class="ms-pr2-ops">
              ${r.status ? `<button class="btn btn-sm" type="button" data-pr-regen-open="ks" ${regenBusy ? 'disabled' : ''}>🔄</button>` : ''}
              ${r.status && r.status !== 'adopted' ? `<button class="btn btn-sm" type="button" data-pr-adj="adopt:ks:${i}">采纳</button>` : ''}
              ${r.status && r.status !== 'discarded' ? `<button class="btn btn-sm" type="button" data-pr-adj="discard:ks:${i}">弃用</button>` : ''}
              <button class="btn btn-sm" type="button" data-pr-del-rng="${i}" title="移除">×</button>
            </span>
          </div>`;
    })
    .join('');

  const addRows = Object.values(rngAdd)
    .map(
      (a) => `<div class="ms-pr2-rng-row">
            <span class="ms-pr2-ts">${fmtPair(a.start, a.end)}</span>
            <span class="badge pass">新增</span>
          </div>`,
    )
    .join('');

  const dupSet = findDupSegIndices(segs);
  const cap = 200;
  const editCount = Object.keys(edits).length;
  const segRows = segs
    .slice(0, cap)
    .map((s, i) => {
      const isEdited = edits[i] != null;
      const low = isLowConfSeg(s);
      const dup = dupSet.has(i);
      const txt = isEdited ? edits[i] : s.text;
      const isEditing = editIdx === i;
      return `<div class="ms-pr2-seg-row${isEdited ? ' is-edited' : ''}${low ? ' is-low' : ''}${dup ? ' is-dup' : ''}">
            <span class="ms-pr2-ts">${fmtSec(s.start)}</span>
            ${
              isEditing
                ? `<input class="input" style="flex:1" value="${escHtml(txt)}" data-pr-edit-in="${i}" />
                   <button class="btn btn-sm btn-primary" type="button" data-pr-save-edit="${i}">存</button>
                   <button class="btn btn-sm" type="button" data-pr-cancel-edit>取消</button>`
                : `<span class="ms-pr2-seg-txt">${escHtml(txt)}</span>
                   <span class="ms-pr2-ops">
                     ${low ? '<span class="badge warn" title="低置信，建议听原声">低置信</span>' : ''}
                     ${dup ? '<span class="badge fail" title="相邻重复">复</span>' : ''}
                     ${isEdited ? '<span class="badge pass">已改</span>' : ''}
                     <button class="btn btn-sm" type="button" data-pr-play="${i}" title="听原声">▶</button>
                     <button class="btn btn-sm" type="button" data-pr-edit="${i}">编辑</button>
                     ${ranges != null ? `<button class="btn btn-sm" type="button" data-pr-add-rng="${i}" ${rngAdd[i] ? 'disabled' : ''}>+段</button>` : ''}
                   </span>`
            }
          </div>`;
    })
    .join('');

  const inlinePort = hasArticle ? 'article' : 'segments';
  const inlineLabel = hasArticle ? '成稿' : '转写/切片';

  return `
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn btn-primary" type="button" data-pr-save-inline="${inlinePort}">📥 将${inlineLabel}存入素材库</button>
          <button class="btn" type="button" data-pr-tray-inline="${inlinePort}">🧺 放入创作篮</button>
        </div>
        <div class="ms-pr2-card">
          <div class="ms-pr2-card-head">
            <h3 class="ms-pr2-card-title">切片 ranges ${rngTitleBadge}</h3>
          </div>
          ${renderRegenBarHtml('ks', regenOpen, regenBusy)}
          <div style="display:flex;flex-direction:column;gap:6px">
            ${rngRows || addRows ? rngRows + addRows : '<p class="action-hint">无切片 ranges（也可从下方转写段落点击「+段」加入）。</p>'}
          </div>
        </div>
        <div class="ms-pr2-card">
          <div class="ms-pr2-card-head">
            <h3 class="ms-pr2-card-title">转写逐段编辑</h3>
            <div style="display:flex;gap:8px;align-items:center">
              <span class="badge ${editCount ? 'pass' : 'queued'}">${editCount ? `已改 ${editCount} 段` : '未修改'}</span>
              <button class="btn btn-sm btn-primary" type="button" data-pr-save-segs>保存编辑</button>
            </div>
          </div>
          <div style="display:flex;flex-direction:column;gap:6px;max-height:420px;overflow-y:auto">
            ${segRows}
          </div>
          ${segs.length > cap ? `<p class="action-hint">仅显示前 ${cap} 段（共 ${segs.length} 段）。</p>` : ''}
        </div>
      `;
}
