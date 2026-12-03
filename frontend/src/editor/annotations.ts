/**
 * B1-2 行锚定编审批注装饰器与 Gutter 标记（Doc 00 §2 / Doc 02 §1.2–1.3）。
 *
 * 严格对齐冻结 EditorialAnnotation Schema：
 * { id, hunk_id?, role: 'fact_checker'|'devils_advocate'|'style_editor',
 *   verdict, severity: 'high'|'medium'|'low', line_start, line_end,
 *   anchor_confidence, original_snippet, comment, evidence_refs,
 *   suggested_replacement?, source, resolution }
 */

import { RangeSet, StateEffect, StateField, type Extension } from '@codemirror/state';
import {
  Decoration,
  type DecorationSet,
  EditorView,
  gutter,
  GutterMarker,
} from '@codemirror/view';
import type { ApplyHunkPatch } from './hunk_diff';

export type EditorialRole = 'fact_checker' | 'devils_advocate' | 'style_editor';
export type EditorialSeverity = 'high' | 'medium' | 'low';

export interface EditorialAnnotation {
  id: string;
  hunk_id?: string;
  role: EditorialRole;
  verdict: string;
  severity: EditorialSeverity;
  line_start: number;
  line_end: number;
  anchor_confidence?: number;
  original_snippet?: string;
  comment: string;
  evidence_refs: string[];
  suggested_replacement?: string;
  source?: string;
  resolution?: 'open' | 'accepted' | 'dismissed' | string;
}

const ROLE_ICON: Record<EditorialRole, string> = {
  fact_checker: 'F',
  devils_advocate: 'D',
  style_editor: 'S',
};

/**
 * 将 1-based 闭区间 [line_start, line_end] 转为 POST /api/article/apply
 * 所需的 0-based 半开区间 [old_start, old_end)（Doc 00 §2 冻结契约）。
 */
export function annotationToHunkPatch(ann: EditorialAnnotation): ApplyHunkPatch | null {
  if (typeof ann.suggested_replacement !== 'string') return null;
  const start = Math.max(1, Math.floor(ann.line_start));
  const end = Math.max(start, Math.floor(ann.line_end));
  return {
    old_start: start - 1,
    old_end: end,
    new_lines: ann.suggested_replacement.replace(/\r\n/g, '\n').split('\n'),
  };
}

export const setAnnotationsEffect = StateEffect.define<readonly EditorialAnnotation[]>();
export const resolveAnnotationEffect = StateEffect.define<{ id: string; resolution: string }>();
export const clearAnnotationsEffect = StateEffect.define<void>();

export const annotationsField = StateField.define<readonly EditorialAnnotation[]>({
  create: () => [],
  update(list, tr) {
    let next = list;
    for (const effect of tr.effects) {
      if (effect.is(setAnnotationsEffect)) {
        next = [...effect.value];
      } else if (effect.is(resolveAnnotationEffect)) {
        next = next.map((a) =>
          a.id === effect.value.id ? { ...a, resolution: effect.value.resolution } : a,
        );
      } else if (effect.is(clearAnnotationsEffect)) {
        next = [];
      }
    }
    return next;
  },
});

class AnnotationGutterMarker extends GutterMarker {
  constructor(
    private readonly ann: EditorialAnnotation,
    private readonly onClick?: (ann: EditorialAnnotation) => void,
  ) {
    super();
  }

  eq(other: AnnotationGutterMarker): boolean {
    return (
      this.ann.id === other.ann.id &&
      this.ann.severity === other.ann.severity &&
      this.ann.resolution === other.ann.resolution
    );
  }

  toDOM(): HTMLElement {
    const badge = document.createElement('button');
    badge.type = 'button';
    badge.className = `cm-ms-annot-marker cm-ms-sev-${this.ann.severity}`;
    badge.dataset.annotationId = this.ann.id;
    badge.dataset.role = this.ann.role;
    badge.title = `[${this.ann.role}/${this.ann.severity}] ${this.ann.comment}`;
    badge.textContent = ROLE_ICON[this.ann.role] ?? '!';
    if (this.onClick) {
      badge.addEventListener('click', () => this.onClick?.(this.ann));
    }
    return badge;
  }
}

export function createAnnotationsExtension(opts: {
  onSelectAnnotation?: (ann: EditorialAnnotation) => void;
} = {}): Extension {
  const lineDecoField = StateField.define<DecorationSet>({
    create: () => Decoration.none,
    update(decos, tr) {
      const touched = tr.effects.some(
        (e) =>
          e.is(setAnnotationsEffect) ||
          e.is(resolveAnnotationEffect) ||
          e.is(clearAnnotationsEffect),
      );
      if (!touched && !tr.docChanged) return decos;
      const list = tr.state.field(annotationsField);
      if (list.length === 0) return Decoration.none;

      const totalLines = tr.state.doc.lines;
      const ranges: Array<{ from: number; deco: Decoration }> = [];
      for (const ann of list) {
        if (ann.resolution && ann.resolution !== 'open') continue;
        const start = Math.max(1, Math.min(ann.line_start, totalLines));
        const end = Math.max(start, Math.min(ann.line_end, totalLines));
        for (let ln = start; ln <= end; ln += 1) {
          const lineInfo = tr.state.doc.line(ln);
          ranges.push({
            from: lineInfo.from,
            deco: Decoration.line({
              attributes: {
                class: `cm-ms-annot-line cm-ms-sev-${ann.severity}`,
                'data-annotation-id': ann.id,
              },
            }),
          });
        }
      }
      ranges.sort((a, b) => a.from - b.from);
      return Decoration.set(
        ranges.map((r) => r.deco.range(r.from)),
        true,
      );
    },
    provide: (f) => EditorView.decorations.from(f),
  });

  const annotGutter = gutter({
    class: 'cm-ms-annot-gutter',
    markers(view) {
      const list = view.state.field(annotationsField);
      if (list.length === 0) return RangeSet.empty;
      const totalLines = view.state.doc.lines;
      const seenLines = new Set<number>();
      const markers: Array<{ from: number; marker: AnnotationGutterMarker }> = [];
      for (const ann of list) {
        if (ann.resolution && ann.resolution !== 'open') continue;
        const ln = Math.max(1, Math.min(ann.line_start, totalLines));
        if (seenLines.has(ln)) continue;
        seenLines.add(ln);
        const lineInfo = view.state.doc.line(ln);
        markers.push({
          from: lineInfo.from,
          marker: new AnnotationGutterMarker(ann, opts.onSelectAnnotation),
        });
      }
      markers.sort((a, b) => a.from - b.from);
      return RangeSet.of(markers.map((m) => m.marker.range(m.from)));
    },
  });

  return [annotationsField, lineDecoField, annotGutter];
}
