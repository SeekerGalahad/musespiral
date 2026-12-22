/**
 * `#plugin-run`（流水线运行）纯 Node Vitest 单测。
 */

import { describe, expect, it } from 'vitest';
import {
  aggregateVerdict,
  applyRangeChanges,
  applySegEdits,
  chainHasPortType,
  findDupSegIndices,
  fmtPair,
  fmtSec,
  isLowConfSeg,
  parsePluginRunHash,
  summarizeRangeVerdicts,
} from '../src/views/plugin_run/store';

describe('plugin-run view v2 pure helpers', () => {
  it('formats timestamps and ranges cleanly', () => {
    expect(fmtSec(0)).toBe('00:00');
    expect(fmtSec(65)).toBe('01:05');
    expect(fmtSec(3661)).toBe('1:01:01');
    expect(fmtPair(12, 75)).toBe('00:12 – 01:15');
  });

  it('detects low-confidence and adjacent duplicate segments', () => {
    expect(isLowConfSeg({ start: 0, end: 1, text: 'a', avg_logprob: -1.2 })).toBe(true);
    expect(isLowConfSeg({ start: 0, end: 1, text: 'a', no_speech_prob: 0.7 })).toBe(true);
    expect(isLowConfSeg({ start: 0, end: 1, text: 'a', avg_logprob: -0.3, no_speech_prob: 0.1 })).toBe(false);

    const dups = findDupSegIndices([
      { start: 0, end: 1, text: '你好' },
      { start: 1, end: 2, text: '你好 ' },
      { start: 2, end: 3, text: '世界' },
    ]);
    expect(Array.from(dups).sort()).toEqual([0, 1]);
  });

  it('applies segment edits immutably and merges range deletions/additions', () => {
    const orig = [{ start: 0, end: 2, text: '原句' }];
    const edited = applySegEdits(orig, { 0: '新句' });
    expect(orig[0].text).toBe('原句');
    expect(edited[0]).toEqual({ start: 0, end: 2, text: '新句', edited: true });

    const ranges = applyRangeChanges(
      [
        { start: 0, end: 5 },
        { start: 5, end: 10 },
      ],
      { 0: true },
      [{ start: 10, end: 15 }],
    );
    expect(ranges).toEqual([
      { start: 5, end: 10 },
      { start: 10, end: 15 },
    ]);
  });

  it('aggregates AI verdicts, detects port types, and parses hash routes', () => {
    expect(aggregateVerdict({ n1: { article: 'draft' }, n2: { article: 'draft' } }, 'article')).toBe('draft');
    expect(aggregateVerdict({ n1: { article: 'draft' }, n2: { article: 'adopted' } }, 'article')).toBe('mixed');
    expect(aggregateVerdict({}, 'article')).toBe('');

    expect(
      chainHasPortType([{ id: 'asr', plugin: { outputs: { s: { type: 'segments' } } } }], 'segments'),
    ).toBe(true);

    expect(
      summarizeRangeVerdicts([{ start: 0, end: 1, status: 'draft' }, { start: 1, end: 2, status: 'adopted' }]),
    ).toEqual({ any: true, draftCount: 1 });

    expect(parsePluginRunHash('#plugin-pipeline?id=demo-flow')).toEqual({
      mode: 'pipe',
      pipeId: 'demo-flow',
      runId: '',
      legacy: false,
    });
    expect(parsePluginRunHash('#plugin-run?run=r-99&legacy_plugin_run=1')).toEqual({
      mode: 'run',
      pipeId: '',
      runId: 'r-99',
      legacy: true,
    });
  });
});
