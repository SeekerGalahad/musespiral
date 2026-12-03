import { undo, undoDepth } from '@codemirror/commands';
import { EditorState, Transaction } from '@codemirror/state';
import { describe, expect, it } from 'vitest';

import {
  annotationToHunkPatch,
  annotationsField,
  setAnnotationsEffect,
  type EditorialAnnotation,
} from '../src/editor/annotations';
import { createCm6State, ExternalSync } from '../src/editor/cm6_shell';
import {
  applyAcceptedHunksToText,
  buildApplyHunksPayload,
  computeDiffHunks,
  type DiffHunk,
} from '../src/editor/hunk_diff';
import { extractOutline } from '../src/editor/outline';
import { matchSlashCommands, SLASH_COMMANDS } from '../src/editor/slash_menu';

describe('CM6 Q3 Undo Stack Isolation & Q5 ExternalSync', () => {
  it('keeps external sync transactions out of undo history', () => {
    let state = createCm6State('Hello world');

    // User edit goes into history
    state = state.update({
      changes: { from: 5, to: 11, insert: ' CM6' },
    }).state;
    expect(state.doc.toString()).toBe('Hello CM6');
    expect(undoDepth(state)).toBe(1);

    // External sync (e.g., SSE / reload) MUST NOT enter undo history
    const extTr = state.update({
      changes: { from: 0, to: state.doc.length, insert: 'External Reload' },
      annotations: [ExternalSync.of(true), Transaction.addToHistory.of(false)],
    });
    expect(extTr.annotation(ExternalSync)).toBe(true);
    state = extTr.state;
    expect(state.doc.toString()).toBe('External Reload');
    expect(undoDepth(state)).toBe(1);

    // Article switch creates brand-new EditorState with empty undo stack
    const nextArticleState = createCm6State('Second article');
    expect(undoDepth(nextArticleState)).toBe(0);
    expect(typeof undo).toBe('function');
  });

  it('tracks editorial annotations in StateField and maps 1-based closed to 0-based half-open', () => {
    const ann: EditorialAnnotation = {
      id: 'ann-1',
      role: 'fact_checker',
      verdict: 'needs_fix',
      severity: 'high',
      line_start: 2,
      line_end: 3,
      comment: 'Check citation number',
      evidence_refs: ['src_42'],
      suggested_replacement: 'Verified line 2\nVerified line 3',
      resolution: 'open',
    };

    const patch = annotationToHunkPatch(ann);
    expect(patch).toEqual({
      old_start: 1,
      old_end: 3,
      new_lines: ['Verified line 2', 'Verified line 3'],
    });

    const state = createCm6State('L1\nL2\nL3\nL4');
    const updated = state.update({ effects: setAnnotationsEffect.of([ann]) }).state;
    expect(updated.field(annotationsField)).toHaveLength(1);
    expect(updated.field(annotationsField)[0].id).toBe('ann-1');
  });
});

describe('Per-Hunk Diff engine (Doc 00 §2 frozen schema)', () => {
  it('computes hunks, builds ascending non-overlapping apply payload, and applies accepted hunks', () => {
    const oldText = 'Line 1\nLine 2\nLine 3\nLine 4\nLine 5\n';
    const newText = 'Line 1\nLine TWO\nLine 3\nLine 4\nLine FIVE\n';
    const hunks = computeDiffHunks(oldText, newText);
    expect(hunks).toHaveLength(2);
    expect(hunks[0].kind).toBe('replace');
    expect(hunks[0].oldStart).toBe(1);
    expect(hunks[0].oldEnd).toBe(2);

    const accepted: DiffHunk[] = hunks.map((h, i) => ({
      ...h,
      status: i === 0 ? 'accepted' : 'rejected',
    }));
    const payload = buildApplyHunksPayload(accepted);
    expect(payload).toEqual([{ old_start: 1, old_end: 2, new_lines: ['Line TWO'] }]);

    const result = applyAcceptedHunksToText(oldText, accepted);
    expect(result).toBe('Line 1\nLine TWO\nLine 3\nLine 4\nLine 5\n');
  });

  it('rejects overlapping accepted hunks', () => {
    const overlapping: DiffHunk[] = [
      {
        id: 'h1',
        index: 0,
        kind: 'replace',
        oldStart: 1,
        oldEnd: 4,
        newStart: 1,
        newEnd: 2,
        oldLines: ['a', 'b', 'c'],
        newLines: ['x'],
        contextBefore: [],
        contextAfter: [],
        status: 'accepted',
      },
      {
        id: 'h2',
        index: 1,
        kind: 'replace',
        oldStart: 3,
        oldEnd: 5,
        newStart: 3,
        newEnd: 4,
        oldLines: ['c', 'd'],
        newLines: ['y'],
        contextBefore: [],
        contextAfter: [],
        status: 'accepted',
      },
    ];
    expect(() => buildApplyHunksPayload(overlapping)).toThrow(/overlap/i);
  });
});

describe('Outline extraction & Slash commands', () => {
  it('extracts H2/H3 outline while ignoring headings inside fenced code blocks', () => {
    const md = [
      '# Title',
      '## Intro',
      '```markdown',
      '## Not A Heading',
      '```',
      '### Details',
      '~~~',
      '### Also Not A Heading',
      '~~~',
      '## Conclusion',
    ].join('\n');

    const outline = extractOutline(md, { minLevel: 2, maxLevel: 3 });
    expect(outline.map((h) => ({ level: h.level, text: h.text, line: h.line }))).toEqual([
      { level: 2, text: 'Intro', line: 2 },
      { level: 3, text: 'Details', line: 6 },
      { level: 2, text: 'Conclusion', line: 10 },
    ]);
  });

  it('matches all 4 slash commands (/cite /img /callout /ai)', () => {
    expect(SLASH_COMMANDS.map((c) => c.label)).toEqual(['/cite', '/img', '/callout', '/ai']);
    expect(matchSlashCommands('/c').map((c) => c.id)).toEqual(['cite', 'callout']);
    expect(matchSlashCommands('/ai').map((c) => c.id)).toEqual(['ai']);
    expect(matchSlashCommands('plain')).toEqual([]);
  });

  it('creates valid EditorState via standard CM6 API', () => {
    const st = EditorState.create({ doc: 'test' });
    expect(st.doc.lines).toBe(1);
  });
});
