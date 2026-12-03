/**
 * B1-2 Per-Hunk Diff 模型、应用构建器与 CM6 行内装饰器（Doc 00 §2 / Doc 02 §1.2–1.3）。
 *
 * 冻结契约：
 * - DiffHunk：{ id, index, kind: 'replace'|'insert'|'delete', oldStart, oldEnd,
 *   newStart, newEnd, oldLines, newLines, contextBefore, contextAfter,
 *   status: 'pending'|'accepted'|'rejected' }（0-based 半开区间 [oldStart, oldEnd)）
 * - POST /api/article/apply 载荷：hunks 按 old_start 严格递增且互不重叠。
 */

import { StateEffect, StateField, type Extension } from '@codemirror/state';
import { Decoration, type DecorationSet, EditorView, WidgetType } from '@codemirror/view';

export type HunkKind = 'replace' | 'insert' | 'delete';
export type HunkStatus = 'pending' | 'accepted' | 'rejected';

export interface DiffHunk {
  id: string;
  index: number;
  kind: HunkKind;
  oldStart: number;
  oldEnd: number;
  newStart: number;
  newEnd: number;
  oldLines: string[];
  newLines: string[];
  contextBefore: string[];
  contextAfter: string[];
  status: HunkStatus;
}

export interface ApplyHunkPatch {
  old_start: number;
  old_end: number;
  new_lines: string[];
}

function splitLines(text: string): string[] {
  const norm = String(text ?? '').replace(/\r\n/g, '\n');
  if (!norm) return [];
  const trimmed = norm.endsWith('\n') ? norm.slice(0, -1) : norm;
  return trimmed.split('\n');
}

/**
 * 计算两个文本之间的 0-based 半开区间 DiffHunk 列表。
 * 在浏览器端若已有 Wave 2 的 window.MSDiffCore.computeHunks，优先委托以复用段落 Myers 引擎。
 */
export function computeDiffHunks(oldText: string, newText: string, contextLines = 2): DiffHunk[] {
  if (typeof window !== 'undefined') {
    const core = (
      window as unknown as {
        MSDiffCore?: { computeHunks?: (a: string, b: string) => DiffHunk[] };
      }
    ).MSDiffCore;
    if (core && typeof core.computeHunks === 'function') {
      return core.computeHunks(oldText, newText);
    }
  }

  const a = splitLines(oldText);
  const b = splitLines(newText);
  const n = a.length;
  const m = b.length;

  let prefix = 0;
  while (prefix < n && prefix < m && a[prefix] === b[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < n - prefix &&
    suffix < m - prefix &&
    a[n - 1 - suffix] === b[m - 1 - suffix]
  ) {
    suffix += 1;
  }

  const aMid = a.slice(prefix, n - suffix);
  const bMid = b.slice(prefix, m - suffix);
  if (aMid.length === 0 && bMid.length === 0) return [];

  // LCS 回溯（中等窗口）或单块回退
  const ops: Array<{ op: 'equal' | 'delete' | 'insert'; aIdx: number; bIdx: number }> = [];
  if (aMid.length * bMid.length <= 250_000) {
    const rows = aMid.length;
    const cols = bMid.length;
    const dp: Int32Array[] = Array.from({ length: rows + 1 }, () => new Int32Array(cols + 1));
    for (let i = rows - 1; i >= 0; i -= 1) {
      for (let j = cols - 1; j >= 0; j -= 1) {
        if (aMid[i] === bMid[j]) {
          dp[i][j] = dp[i + 1][j + 1] + 1;
        } else {
          dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
        }
      }
    }
    let i = 0;
    let j = 0;
    while (i < rows && j < cols) {
      if (aMid[i] === bMid[j]) {
        ops.push({ op: 'equal', aIdx: prefix + i, bIdx: prefix + j });
        i += 1;
        j += 1;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        ops.push({ op: 'delete', aIdx: prefix + i, bIdx: prefix + j });
        i += 1;
      } else {
        ops.push({ op: 'insert', aIdx: prefix + i, bIdx: prefix + j });
        j += 1;
      }
    }
    while (i < rows) {
      ops.push({ op: 'delete', aIdx: prefix + i, bIdx: prefix + j });
      i += 1;
    }
    while (j < cols) {
      ops.push({ op: 'insert', aIdx: prefix + i, bIdx: prefix + j });
      j += 1;
    }
  } else {
    for (let i = 0; i < aMid.length; i += 1) {
      ops.push({ op: 'delete', aIdx: prefix + i, bIdx: prefix });
    }
    for (let j = 0; j < bMid.length; j += 1) {
      ops.push({ op: 'insert', aIdx: n - suffix, bIdx: prefix + j });
    }
  }

  const hunks: DiffHunk[] = [];
  let idx = 0;
  while (idx < ops.length) {
    if (ops[idx].op === 'equal') {
      idx += 1;
      continue;
    }
    const oldLines: string[] = [];
    const newLines: string[] = [];
    const oldStart = ops[idx].aIdx;
    const newStart = ops[idx].bIdx;
    let oldEnd = oldStart;
    let newEnd = newStart;
    while (idx < ops.length && ops[idx].op !== 'equal') {
      if (ops[idx].op === 'delete') {
        oldLines.push(a[ops[idx].aIdx]);
        oldEnd = ops[idx].aIdx + 1;
      } else {
        newLines.push(b[ops[idx].bIdx]);
        newEnd = ops[idx].bIdx + 1;
      }
      idx += 1;
    }
    const kind: HunkKind =
      oldLines.length > 0 && newLines.length > 0
        ? 'replace'
        : newLines.length > 0
          ? 'insert'
          : 'delete';
    const hunkIndex = hunks.length;
    hunks.push({
      id: `hunk-${hunkIndex}-${oldStart}-${oldEnd}`,
      index: hunkIndex,
      kind,
      oldStart,
      oldEnd,
      newStart,
      newEnd,
      oldLines,
      newLines,
      contextBefore: a.slice(Math.max(0, oldStart - contextLines), oldStart),
      contextAfter: a.slice(oldEnd, Math.min(a.length, oldEnd + contextLines)),
      status: 'pending',
    });
  }

  return hunks;
}

/**
 * 将已采纳的 DiffHunk 转为 POST /api/article/apply 所需的升序、互不重叠 patch 列表。
 */
export function buildApplyHunksPayload(hunks: readonly DiffHunk[]): ApplyHunkPatch[] {
  const accepted = hunks
    .filter((h) => h.status === 'accepted')
    .map((h) => ({
      old_start: h.oldStart,
      old_end: h.oldEnd,
      new_lines: [...h.newLines],
    }))
    .sort((x, y) => x.old_start - y.old_start || x.old_end - y.old_end);

  for (let i = 1; i < accepted.length; i += 1) {
    if (accepted[i].old_start < accepted[i - 1].old_end) {
      throw new Error(
        `Hunk overlap detected: [${accepted[i - 1].old_start}, ${accepted[i - 1].old_end}) overlaps [${accepted[i].old_start}, ${accepted[i].old_end})`,
      );
    }
  }
  return accepted;
}

/**
 * 纯函数：按已采纳的 hunks 合成目标文本（供预览、乐观应用与单测）。
 */
export function applyAcceptedHunksToText(oldText: string, hunks: readonly DiffHunk[]): string {
  const patches = buildApplyHunksPayload(hunks);
  if (patches.length === 0) return oldText;
  const trailingNl = oldText.endsWith('\n');
  const lines = splitLines(oldText);
  const out: string[] = [];
  let cursor = 0;

  for (const patch of patches) {
    while (cursor < patch.old_start && cursor < lines.length) {
      out.push(lines[cursor]);
      cursor += 1;
    }
    out.push(...patch.new_lines);
    cursor = patch.old_end;
  }
  while (cursor < lines.length) {
    out.push(lines[cursor]);
    cursor += 1;
  }

  return out.join('\n') + (trailingNl && out.length > 0 ? '\n' : '');
}

// ── CM6 Per-Hunk 行内装饰器 ──────────────────────────────────────────────

export const setHunksEffect = StateEffect.define<readonly DiffHunk[]>();
export const updateHunkStatusEffect = StateEffect.define<{ id: string; status: HunkStatus }>();
export const clearHunksEffect = StateEffect.define<void>();

export interface HunkActionCallbacks {
  onAccept?: (hunk: DiffHunk, view: EditorView) => void;
  onReject?: (hunk: DiffHunk, view: EditorView) => void;
}

class HunkActionWidget extends WidgetType {
  constructor(
    private readonly hunk: DiffHunk,
    private readonly callbacks: HunkActionCallbacks,
  ) {
    super();
  }

  eq(other: HunkActionWidget): boolean {
    return this.hunk.id === other.hunk.id && this.hunk.status === other.hunk.status;
  }

  toDOM(view: EditorView): HTMLElement {
    const wrap = document.createElement('div');
    wrap.className = `cm-ms-hunk-bar cm-ms-hunk-${this.hunk.status}`;
    wrap.dataset.hunkId = this.hunk.id;

    const label = document.createElement('span');
    label.className = 'cm-ms-hunk-label';
    label.textContent = `Hunk #${this.hunk.index + 1} (${this.hunk.kind})`;
    wrap.appendChild(label);

    const acceptBtn = document.createElement('button');
    acceptBtn.type = 'button';
    acceptBtn.className = 'cm-ms-hunk-btn cm-ms-hunk-accept';
    acceptBtn.textContent = '采纳';
    acceptBtn.addEventListener('click', () => {
      view.dispatch({
        effects: updateHunkStatusEffect.of({ id: this.hunk.id, status: 'accepted' }),
      });
      this.callbacks.onAccept?.(this.hunk, view);
    });
    wrap.appendChild(acceptBtn);

    const rejectBtn = document.createElement('button');
    rejectBtn.type = 'button';
    rejectBtn.className = 'cm-ms-hunk-btn cm-ms-hunk-reject';
    rejectBtn.textContent = '拒绝';
    rejectBtn.addEventListener('click', () => {
      view.dispatch({
        effects: updateHunkStatusEffect.of({ id: this.hunk.id, status: 'rejected' }),
      });
      this.callbacks.onReject?.(this.hunk, view);
    });
    wrap.appendChild(rejectBtn);

    return wrap;
  }

  ignoreEvent(): boolean {
    return true;
  }
}

export const hunkListField = StateField.define<readonly DiffHunk[]>({
  create: () => [],
  update(hunks, tr) {
    let next = hunks;
    for (const effect of tr.effects) {
      if (effect.is(setHunksEffect)) {
        next = [...effect.value];
      } else if (effect.is(updateHunkStatusEffect)) {
        next = next.map((h) =>
          h.id === effect.value.id ? { ...h, status: effect.value.status } : h,
        );
      } else if (effect.is(clearHunksEffect)) {
        next = [];
      }
    }
    return next;
  },
});

export function createHunkDiffExtension(callbacks: HunkActionCallbacks = {}): Extension {
  const decoField = StateField.define<DecorationSet>({
    create: () => Decoration.none,
    update(decos, tr) {
      const hasHunkEffect = tr.effects.some(
        (e) => e.is(setHunksEffect) || e.is(updateHunkStatusEffect) || e.is(clearHunksEffect),
      );
      if (!hasHunkEffect && !tr.docChanged) return decos;
      const hunks = tr.state.field(hunkListField);
      if (hunks.length === 0) return Decoration.none;

      const items: Array<{ from: number; deco: Decoration }> = [];
      const totalLines = tr.state.doc.lines;

      for (const hunk of hunks) {
        if (hunk.status === 'rejected') continue;
        const startLine = Math.max(1, Math.min(hunk.oldStart + 1, totalLines));
        const endLine = Math.max(startLine, Math.min(Math.max(hunk.oldEnd, hunk.oldStart + 1), totalLines));
        const lineInfo = tr.state.doc.line(startLine);
        items.push({
          from: lineInfo.from,
          deco: Decoration.widget({
            widget: new HunkActionWidget(hunk, callbacks),
            side: -1,
            block: true,
          }),
        });
        for (let ln = startLine; ln <= endLine; ln += 1) {
          const info = tr.state.doc.line(ln);
          items.push({
            from: info.from,
            deco: Decoration.line({
              attributes: {
                class: `cm-ms-hunk-line cm-ms-hunk-line-${hunk.kind}`,
                'data-hunk-id': hunk.id,
              },
            }),
          });
        }
      }

      items.sort((x, y) => x.from - y.from);
      return Decoration.set(
        items.map((item) => item.deco.range(item.from)),
        true,
      );
    },
    provide: (f) => EditorView.decorations.from(f),
  });

  return [hunkListField, decoField];
}

/**
 * 作为单次原子用户事务将单个 Hunk 写入 CM6（允许 ⌘Z 直接撤销，满足 Q3）。
 */
export function applyHunkAsUserTransaction(view: EditorView, hunk: DiffHunk): boolean {
  const totalLines = view.state.doc.lines;
  const startLineNum = Math.max(1, Math.min(hunk.oldStart + 1, totalLines));
  const from = view.state.doc.line(startLineNum).from;

  let to = from;
  if (hunk.oldEnd > hunk.oldStart) {
    const endLineNum = Math.max(startLineNum, Math.min(hunk.oldEnd, totalLines));
    to = view.state.doc.line(endLineNum).to;
  }

  const insert = hunk.newLines.join('\n');
  view.dispatch({
    changes: { from, to, insert },
    effects: updateHunkStatusEffect.of({ id: hunk.id, status: 'accepted' }),
  });
  return true;
}
