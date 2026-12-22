/**
 * B1-2 CodeMirror 6 懒加载编辑器壳（独立 chunk `editor-cm6`；Doc 02 §1.2–1.3 / §4 Q3 & Q5）。
 *
 * 架构五问保障：
 * - Q1 状态归谁：编辑器正文文本归 CM6 EditorState.doc 唯一持有；
 * - Q3 撤销隔离：所有外部/程序写入通过 `applyExternalChange(view, changes, { addToHistory: false })`
 *   附加 `ExternalSync` 与 `Transaction.addToHistory.of(false)`，绝不污染用户 ⌘Z；
 *   切换文章时通过 `resetDocument()` 重建 EditorState，物理隔离不同文章的撤销栈；
 * - Q5 并发防环：`updateListener` 仅在 `tr.docChanged && !tr.annotation(ExternalSync)` 时置脏。
 */

import { defaultKeymap, history, historyKeymap } from '@codemirror/commands';
import { markdown } from '@codemirror/lang-markdown';
import { search, searchKeymap } from '@codemirror/search';
import {
  Annotation,
  EditorState,
  Transaction,
  type ChangeSpec,
  type Extension,
} from '@codemirror/state';
import {
  Decoration,
  EditorView,
  MatchDecorator,
  ViewPlugin,
  highlightActiveLine,
  keymap,
  lineNumbers,
  type DecorationSet,
  type ViewUpdate,
} from '@codemirror/view';

import {
  createAnnotationsExtension,
  setAnnotationsEffect,
  type EditorialAnnotation,
} from './annotations';
import {
  applyHunkAsUserTransaction,
  createHunkDiffExtension,
  setHunksEffect,
  type DiffHunk,
  type HunkActionCallbacks,
} from './hunk_diff';
import { extractOutline, jumpToHeading, type OutlineHeading } from './outline';
import { createSlashMenuExtension, type SlashActionHandler } from './slash_menu';

export const ExternalSync = Annotation.define<boolean>();

export interface ExternalChangeOptions {
  addToHistory?: boolean;
}

export interface Cm6ShellOptions {
  parent: HTMLElement;
  doc?: string;
  readOnly?: boolean;
  onUserChange?: (docText: string, update: ViewUpdate) => void;
  onSave?: (docText: string) => void;
  onSlashAction?: SlashActionHandler;
  onSelectAnnotation?: (ann: EditorialAnnotation) => void;
  hunkCallbacks?: HunkActionCallbacks;
  /** Q3 光标感知（B1-S2 §3.5.2）：选区落点变化时上报 1 基行号。
   *  只读回调——回调内**绝不**派发 transaction，故对撤销栈零污染。 */
  onCursorLineChange?: (line1: number) => void;
}

export interface Cm6ShellHandle {
  readonly view: EditorView;
  getValue(): string;
  setValueExternal(text: string): void;
  resetDocument(text: string): void;
  applyUserChange(from: number, to: number, insert: string): void;
  insertAtCursor(text: string): void;
  setAnnotations(annotations: readonly EditorialAnnotation[]): void;
  setHunks(hunks: readonly DiffHunk[]): void;
  acceptHunk(hunk: DiffHunk): boolean;
  getOutline(): OutlineHeading[];
  jumpToLine(line: number): void;
  getCursor(): { line: number; ch: number; anchor: number; head: number };
  focus(): void;
  destroy(): void;
}

/**
 * Q3 撤销隔离统一入口：程序写入默认不进入历史栈且带 ExternalSync 标记。
 */
export function applyExternalChange(
  view: EditorView,
  changes: ChangeSpec,
  opts: ExternalChangeOptions = {},
): void {
  const addToHistory = opts.addToHistory ?? false;
  view.dispatch({
    changes,
    annotations: [
      ExternalSync.of(true),
      Transaction.addToHistory.of(addToHistory),
    ],
  });
}

/**
 * 构建带标准扩展的 CM6 EditorState（抽离为纯工厂，便于切换文章时重建隔离撤销栈与单测）。
 */
const fenceCommentDecorator = new MatchDecorator({
  regexp: /<!--\s*\/?ms:[^>]*-->/g,
  decoration: Decoration.mark({ class: 'ms-cm-fence-comment' }),
});

const fenceCommentPlugin = ViewPlugin.fromClass(
  class {
    decorations: DecorationSet;
    constructor(view: EditorView) {
      this.decorations = fenceCommentDecorator.createDeco(view);
    }
    update(update: ViewUpdate): void {
      this.decorations = fenceCommentDecorator.updateDeco(update, this.decorations);
    }
  },
  { decorations: (v) => v.decorations },
);

const fenceCommentTheme = EditorView.baseTheme({
  '.ms-cm-fence-comment': {
    opacity: '0.52',
    fontFamily: 'var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace)',
    fontSize: '0.86em',
    letterSpacing: '0.01em',
  },
});

export function createCm6State(
  doc: string,
  opts: Omit<Cm6ShellOptions, 'parent' | 'doc'> = {},
): EditorState {
  // Q3 光标感知：per-state 记录上次上报行号，避免同行动作重复触发（B1-S2 §3.5.2）。
  let lastCursorLine = -1;
  const extensions: Extension[] = [
    lineNumbers(),
    highlightActiveLine(),
    history(),
    markdown(),
    search(),
    fenceCommentPlugin,
    fenceCommentTheme,
    createAnnotationsExtension({ onSelectAnnotation: opts.onSelectAnnotation }),
    createHunkDiffExtension(opts.hunkCallbacks),
    createSlashMenuExtension(opts.onSlashAction),
    keymap.of([
      {
        key: 'Mod-s',
        run(view) {
          opts.onSave?.(view.state.doc.toString());
          return true;
        },
      },
      ...defaultKeymap,
      ...historyKeymap,
      ...searchKeymap,
    ]),
    EditorView.lineWrapping,
    EditorView.updateListener.of((update) => {
      // 光标感知（B1-S2 §3.5.2）：仅选区变化（selectionSet）且非 IME 组合、行号确实变化时
      // 上报 1 基行号；本分支只读、零 dispatch，故不污染撤销栈，也不与下方标脏逻辑耦合。
      if (opts.onCursorLineChange && update.selectionSet && !update.view.composing) {
        const line1 = update.state.doc.lineAt(update.state.selection.main.head).number;
        if (line1 !== lastCursorLine) {
          lastCursorLine = line1;
          opts.onCursorLineChange(line1);
        }
      }
      if (!update.docChanged) return;
      // 04 §4.3 / §八 #5：IME 组合输入期间不标脏、不触发自动保存（组合未提交时的
      // 中间态不该落盘）；compositionend 提交后 CM6 会再发一次 docChanged（composing=false），
      // 那次照常标脏并进入 1,500ms 防抖。
      if (update.view.composing) return;
      // Q5：忽略所有由 ExternalSync 产生的程序写入，防止「外部写入→标脏→保存→重载」死循环
      const isExternalOnly =
        update.transactions.length > 0 &&
        update.transactions.every((tr) => tr.annotation(ExternalSync) === true);
      if (isExternalOnly) return;
      opts.onUserChange?.(update.state.doc.toString(), update);
    }),
  ];

  if (opts.readOnly) {
    extensions.push(EditorState.readOnly.of(true));
  }

  return EditorState.create({
    doc: String(doc ?? ''),
    extensions,
  });
}

export function mountCm6Shell(opts: Cm6ShellOptions): Cm6ShellHandle {
  const stateOpts: Omit<Cm6ShellOptions, 'parent' | 'doc'> = {
    readOnly: opts.readOnly,
    onUserChange: opts.onUserChange,
    onSave: opts.onSave,
    onSlashAction: opts.onSlashAction,
    onSelectAnnotation: opts.onSelectAnnotation,
    hunkCallbacks: opts.hunkCallbacks,
    onCursorLineChange: opts.onCursorLineChange,
  };

  const view = new EditorView({
    state: createCm6State(opts.doc ?? '', stateOpts),
    parent: opts.parent,
  });

  return {
    view,
    getValue(): string {
      return view.state.doc.toString();
    },
    setValueExternal(text: string): void {
      const current = view.state.doc.toString();
      if (current === text) return;
      applyExternalChange(
        view,
        { from: 0, to: view.state.doc.length, insert: text },
        { addToHistory: false },
      );
    },
    resetDocument(text: string): void {
      // Q3：切换文章时重建 EditorState，物理隔离不同文章的撤销栈
      view.setState(createCm6State(text, stateOpts));
    },
    applyUserChange(from: number, to: number, insert: string): void {
      view.dispatch({ changes: { from, to, insert } });
    },
    insertAtCursor(text: string): void {
      const sel = view.state.selection.main;
      view.dispatch({
        changes: { from: sel.from, to: sel.to, insert: text },
        selection: { anchor: sel.from + text.length },
      });
      view.focus();
    },
    setAnnotations(annotations: readonly EditorialAnnotation[]): void {
      view.dispatch({ effects: setAnnotationsEffect.of(annotations) });
    },
    setHunks(hunks: readonly DiffHunk[]): void {
      view.dispatch({ effects: setHunksEffect.of(hunks) });
    },
    acceptHunk(hunk: DiffHunk): boolean {
      return applyHunkAsUserTransaction(view, hunk);
    },
    getOutline(): OutlineHeading[] {
      return extractOutline(view.state.doc.toString(), { minLevel: 2, maxLevel: 3 });
    },
    jumpToLine(line: number): void {
      jumpToHeading(view, { line });
    },
    getCursor(): { line: number; ch: number; anchor: number; head: number } {
      const main = view.state.selection.main;
      const lineInfo = view.state.doc.lineAt(main.head);
      return {
        line: lineInfo.number - 1,
        ch: main.head - lineInfo.from,
        anchor: main.anchor,
        head: main.head,
      };
    },
    focus(): void {
      view.focus();
    },
    destroy(): void {
      view.destroy();
    },
  };
}
