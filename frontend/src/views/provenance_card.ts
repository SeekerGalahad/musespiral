/**
 * 文章 / 书稿血统条。只读，按需装载。
 */

import { getJSON } from '../core/api';
import './provenance_card.css';

export interface BlockBreakdown {
  human?: number;
  edited?: number;
  ai_kept?: number;
  source_ref?: number;
  human_ratio?: number;
  edited_ratio?: number;
  ai_kept_ratio?: number;
  source_ref_ratio?: number;
}

export interface ProvenanceCitations {
  total_tokens?: number;
  resolved_count?: number;
  broken_count?: number;
  unique_sources?: number;
  coverage_ratio?: number;
}

export interface ProvenanceSlop {
  score?: number | null;
  grade?: string | null;
  threshold?: number | null;
}

export interface ProvenanceReport {
  ok?: boolean;
  evidence_level?: string;
  human_ratio?: number | null;
  block_breakdown?: BlockBreakdown | null;
  citations?: ProvenanceCitations | null;
  slop?: ProvenanceSlop | null;
  disclosure_footnote?: string;
  note?: string;
  error?: string;
}

/** 没有块级记录时不展示百分比。 */
export const showsHumanPercent = (report: ProvenanceReport): boolean =>
  report.evidence_level !== 'version_only' && typeof report.human_ratio === 'number';

export const formatBreakdownText = (b: BlockBreakdown | null | undefined): string => {
  if (!b) return '';
  return `手写 ${b.human_ratio ?? 0}% · 改写 ${b.edited_ratio ?? 0}% · AI保留 ${b.ai_kept_ratio ?? 0}% · 引用 ${b.source_ref_ratio ?? 0}%`;
};

export const formatCitationsText = (c: ProvenanceCitations | null | undefined): string => {
  if (!c) return '';
  const broken = Number(c.broken_count ?? 0);
  const base = `引文 ${c.resolved_count ?? 0}/${c.total_tokens ?? 0}（独立源 ${c.unique_sources ?? 0}）`;
  return broken > 0 ? `${base} · 断链 ${broken}` : base;
};

export function mountProvenanceCard(
  host: HTMLElement,
  target: { targetType: 'article' | 'book'; target: string },
): { destroy: () => void } {
  let ticket = 0;
  const mine = ++ticket;
  host.replaceChildren();
  const line = document.createElement('p');
  line.className = 'pv-line';
  line.textContent = '正在读取血统…';
  const meta = document.createElement('div');
  meta.className = 'pv-meta';
  const copy = document.createElement('button');
  copy.type = 'button';
  copy.className = 'btn';
  copy.textContent = '复制披露脚注';
  copy.hidden = true;
  host.append(line, meta, copy);
  let footnote = '';
  copy.addEventListener('click', () => {
    if (!footnote || !host.isConnected) return;
    if (!navigator.clipboard?.writeText) {
      copy.textContent = '当前环境不支持剪贴板';
      return;
    }
    void navigator.clipboard.writeText(footnote).then(() => {
      if (host.isConnected) copy.textContent = '已复制';
    }).catch(() => {
      if (host.isConnected) copy.textContent = '复制失败';
    });
  });
  const query = `/api/provenance/report?target_type=${encodeURIComponent(target.targetType)}&target=${encodeURIComponent(target.target)}`;
  void getJSON<ProvenanceReport>(query).then((report) => {
    if (mine !== ticket || !host.isConnected) return;
    footnote = String(report.disclosure_footnote ?? '');
    if (showsHumanPercent(report)) {
      line.textContent = `手写/改写占比 ${report.human_ratio}%`;
    } else {
      line.textContent = footnote || String(report.note || '没有块级人机记录');
    }
    meta.replaceChildren();
    const breakdownText = formatBreakdownText(report.block_breakdown);
    if (breakdownText) {
      const bEl = document.createElement('p');
      bEl.className = 'pv-detail';
      bEl.textContent = breakdownText;
      meta.append(bEl);
    }
    const citText = formatCitationsText(report.citations);
    if (citText) {
      const cEl = document.createElement('span');
      cEl.className = 'pv-citations';
      cEl.textContent = citText;
      meta.append(cEl);
    }
    if (report.slop && report.slop.score != null) {
      const badge = document.createElement('span');
      const grade = String(report.slop.grade ?? '');
      badge.className = `badge ${grade === 'clean' || grade === 'low' ? 'pass' : 'warn'} pv-slop`;
      badge.textContent = `AI 腔 ${report.slop.score}${grade ? ` (${grade})` : ''}`;
      meta.append(badge);
    }
    copy.hidden = !footnote;
  }).catch((err: unknown) => {
    if (mine !== ticket || !host.isConnected) return;
    line.textContent = err instanceof Error ? err.message : '血统读取失败';
  });
  return { destroy: () => { ticket += 1; host.replaceChildren(); } };
}
