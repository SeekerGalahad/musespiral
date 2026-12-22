/**
 * `#plugin-run`（流水线运行）纯状态与数据助手（零 DOM 依赖）。
 */

import type { PipelineNodeDef, PipelineNodeManifest, PipelineRangeItem, PipelineSegmentItem } from './api';

export interface PluginRunHashParams {
  mode: 'pick' | 'pipe' | 'run';
  pipeId: string;
  runId: string;
  legacy: boolean;
}

export function fmtSec(sec: number): string {
  const total = Math.max(0, Math.floor(Number(sec) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const p2 = (n: number): string => String(n).padStart(2, '0');
  return `${h ? `${h}:` : ''}${p2(m)}:${p2(s)}`;
}

export function fmtPair(a: number, b: number): string {
  return `${fmtSec(a)} – ${fmtSec(b)}`;
}

export function isLowConfSeg(seg: PipelineSegmentItem): boolean {
  return (
    (seg.avg_logprob != null && seg.avg_logprob < -1) ||
    (seg.no_speech_prob != null && seg.no_speech_prob > 0.6)
  );
}

export function findDupSegIndices(segs: PipelineSegmentItem[]): Set<number> {
  const dup = new Set<number>();
  let prev = '';
  for (let i = 0; i < segs.length; i += 1) {
    const t = String(segs[i]?.text ?? '').replace(/\s+/g, '');
    if (t && t === prev) {
      dup.add(i);
      dup.add(i - 1);
    }
    prev = t;
  }
  return dup;
}

export function applySegEdits(
  segs: PipelineSegmentItem[],
  edits: Record<number, string>,
): PipelineSegmentItem[] {
  return segs.map((s, i) =>
    edits[i] == null ? s : { ...s, text: edits[i], edited: true },
  );
}

export function applyRangeChanges(
  ranges: PipelineRangeItem[],
  delMap: Record<number, boolean>,
  addList: PipelineRangeItem[],
): PipelineRangeItem[] {
  return ranges.filter((_, i) => !delMap[i]).concat(addList);
}

export function aggregateVerdict(
  verdicts: Record<string, Record<string, string>> | null | undefined,
  port: string,
): string {
  let st = '';
  for (const nodeVerdicts of Object.values(verdicts ?? {})) {
    const p = nodeVerdicts?.[port];
    if (p == null) continue;
    st = st && st !== p ? 'mixed' : p;
  }
  return st;
}

export function chainHasPortType(
  nodes: PipelineNodeDef[] | null | undefined,
  portType: string,
): boolean {
  return (nodes ?? []).some((n) => {
    const m = typeof n.plugin === 'object' && n.plugin ? (n.plugin as PipelineNodeManifest) : null;
    return Object.values(m?.outputs ?? {}).some((o) => o?.type === portType);
  });
}

export function summarizeRangeVerdicts(
  ranges: PipelineRangeItem[] | null | undefined,
): { any: boolean; draftCount: number } {
  let any = false;
  let draftCount = 0;
  for (const r of ranges ?? []) {
    if (!r?.status) continue;
    any = true;
    if (r.status === 'draft') draftCount += 1;
  }
  return { any, draftCount };
}

export function parsePluginRunHash(hash: string): PluginRunHashParams {
  const raw = String(hash || '').replace(/^#/, '');
  const qIdx = raw.indexOf('?');
  if (qIdx < 0) {
    return { mode: 'pick', pipeId: '', runId: '', legacy: false };
  }
  const sp = new URLSearchParams(raw.slice(qIdx + 1));
  const leg = sp.get('legacy_plugin_run') || '';
  const legacy = leg === '1' || leg.toLowerCase() === 'true';
  const runId = sp.get('run') || '';
  if (runId) {
    return { mode: 'run', pipeId: '', runId, legacy };
  }
  const pipeId = sp.get('id') || '';
  if (pipeId) {
    return { mode: 'pipe', pipeId, runId: '', legacy };
  }
  return { mode: 'pick', pipeId: '', runId: '', legacy };
}
