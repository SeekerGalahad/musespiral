/**
 * #book 写作台工效与可读性增强块（Stage 3 独立懒加载模块，保护 book_desk.ts 字节门禁）。
 * 职责：正文字号循环切换（15/17/19px）、节拍工作区折叠记忆、本地 UI 偏好持久化。
 */

import { el as elBase } from '../core/dom';

export const PROSE_FONT_SIZES = [15, 17, 19] as const;
export const DEFAULT_PROSE_FONT_SIZE = 16;

const KEY_FONT = 'ms.book.fontSize';
const KEY_WORK = 'ms.book.workOpen';

/** 纯函数：在 [15, 17, 19] 档位中循环切换正文字号。 */
export function nextProseFontSize(cur: number): number {
  const idx = PROSE_FONT_SIZES.indexOf(cur as (typeof PROSE_FONT_SIZES)[number]);
  if (idx < 0) {
    return cur <= 15 ? 17 : cur >= 19 ? 15 : 17;
  }
  return PROSE_FONT_SIZES[(idx + 1) % PROSE_FONT_SIZES.length];
}

/** 纯函数：节拍工作区折叠摘要文案。 */
export function beatWorkSummary(cardsCount: number): string {
  return cardsCount > 0 ? `节拍工作区 · ${cardsCount} 项待处理` : '节拍工作区';
}

export function readBookUiPrefs(): { fontSize: number; workOpen: boolean } {
  let fontSize = DEFAULT_PROSE_FONT_SIZE;
  let workOpen = true;
  try {
    const rawFs = Number(localStorage.getItem(KEY_FONT));
    if (Number.isFinite(rawFs) && rawFs >= 14 && rawFs <= 22) fontSize = rawFs;
    const rawWork = localStorage.getItem(KEY_WORK);
    if (rawWork === '0') workOpen = false;
  } catch {
    /* 无痕/受限环境静默回落默认 */
  }
  return { fontSize, workOpen };
}

export function saveBookUiPref(key: 'fontSize' | 'workOpen', val: number | boolean): void {
  try {
    localStorage.setItem(key === 'fontSize' ? KEY_FONT : KEY_WORK, typeof val === 'boolean' ? (val ? '1' : '0') : String(val));
  } catch {
    /* ignore */
  }
}

export function applyProseFontSize(editorHost: HTMLElement, size: number): void {
  editorHost.style.setProperty('--bk-prose-fs', `${size}px`);
}

export function createFontCycleButton(getSize: () => number, onChange: (next: number) => void): HTMLButtonElement {
  const btn = elBase('button', {
    className: 'btn btn-ghost btn-sm bk-font-btn',
    type: 'button',
    title: '切换正文字号（15 / 17 / 19 px）',
  }, [`字号 ${getSize()}px`]);
  btn.addEventListener('click', () => {
    const next = nextProseFontSize(getSize());
    saveBookUiPref('fontSize', next);
    btn.textContent = `字号 ${next}px`;
    onChange(next);
  });
  return btn;
}

/** 为 .bk-beat-work 顶部注入折叠控制行（不改变内部 ghost/cand 卡片结构）。 */
export function decorateBeatWorkDrawer(
  workEl: HTMLElement,
  open: boolean,
  onToggle: (nextOpen: boolean) => void,
): void {
  if (workEl.hidden) return;
  const cards = workEl.querySelectorAll('.bk-ghost, .bk-cand').length;
  if (!cards) return;
  workEl.classList.toggle('is-collapsed', !open);
  const bar = elBase('div', { className: 'bk-work-head' }, [
    elBase('span', { className: 'bk-work-title' }, [beatWorkSummary(cards)]),
  ]);
  const btn = elBase('button', {
    className: 'btn btn-ghost btn-sm',
    type: 'button',
    'aria-expanded': open ? 'true' : 'false',
  }, [open ? '收起' : '展开']);
  btn.addEventListener('click', () => {
    const next = !open;
    saveBookUiPref('workOpen', next);
    onToggle(next);
  });
  bar.appendChild(btn);
  workEl.insertBefore(bar, workEl.firstChild);
}
