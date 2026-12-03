/**
 * B1-2 Markdown 大纲提取与 CM6 跳转（Doc 02 §1.2–1.3）。
 *
 * - 跳过围栏代码块（``` / ~~~）内的伪标题；
 * - 提取 H1–H4（默认供左栏展示 H2/H3 折叠大纲）并计算 1-based 行号与字符偏移。
 */

import type { EditorView } from '@codemirror/view';

export interface OutlineHeading {
  level: number;
  text: string;
  line: number;
  offset: number;
  id: string;
}

const HEADING_RE = /^(#{1,6})\s+(.+?)\s*#*\s*$/;
const FENCE_RE = /^(`{3,}|~{3,})/;

export function extractOutline(
  markdown: string,
  opts: { minLevel?: number; maxLevel?: number } = {},
): OutlineHeading[] {
  const minLevel = opts.minLevel ?? 1;
  const maxLevel = opts.maxLevel ?? 4;
  const lines = String(markdown ?? '').replace(/\r\n/g, '\n').split('\n');
  const headings: OutlineHeading[] = [];
  let inFence: string | null = null;
  let offset = 0;

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const fenceMatch = FENCE_RE.exec(line.trimStart());
    if (fenceMatch) {
      const marker = fenceMatch[1][0];
      if (!inFence) {
        inFence = marker;
      } else if (inFence === marker) {
        inFence = null;
      }
      offset += line.length + 1;
      continue;
    }

    if (!inFence) {
      const m = HEADING_RE.exec(line);
      if (m) {
        const level = m[1].length;
        if (level >= minLevel && level <= maxLevel) {
          const text = m[2].trim();
          headings.push({
            level,
            text,
            line: i + 1,
            offset,
            id: `h-${i + 1}-${headings.length}`,
          });
        }
      }
    }

    offset += line.length + 1;
  }

  return headings;
}

export function jumpToHeading(view: EditorView, heading: Pick<OutlineHeading, 'line'>): void {
  const maxLines = view.state.doc.lines;
  const clamped = Math.max(1, Math.min(heading.line, maxLines));
  const lineInfo = view.state.doc.line(clamped);
  view.dispatch({
    selection: { anchor: lineInfo.from },
    scrollIntoView: true,
  });
  view.focus();
}

export function renderOutlineList(
  container: HTMLElement,
  headings: readonly OutlineHeading[],
  onSelect: (heading: OutlineHeading) => void,
): void {
  container.textContent = '';
  if (headings.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'action-hint';
    empty.textContent = '暂无 H2/H3 标题大纲。';
    container.appendChild(empty);
    return;
  }

  const list = document.createElement('ul');
  list.className = 'wb-outline-list';
  for (const h of headings) {
    const li = document.createElement('li');
    li.className = `wb-outline-item wb-outline-l${h.level}`;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'wb-outline-btn';
    btn.dataset.line = String(h.line);
    btn.textContent = h.text;
    btn.addEventListener('click', () => onSelect(h));
    li.appendChild(btn);
    list.appendChild(li);
  }
  container.appendChild(list);
}
