/**
 * Studio 2.0 Phase 1 · 设置控制台 2.0 的 DOM 小件与弹窗（Lane 2 / S3）。
 *
 * `el` / `btn` 是各分区共用的安全建节点助手（只走 textContent，零 innerHTML）；
 * `openModal` 是「单屏唯一朱砂红主按钮」的执行点——弹窗打开时把底页已有
 * `.btn-primary` 降级、关闭时精确还原 className，确认键是弹窗内唯一主按钮。
 */
import type { ModalHandle, ModalOptions } from './settings_v2_contract';

export const el = <K extends keyof HTMLElementTagNameMap>(
  tag: K,
  cls = '',
  text?: string,
): HTMLElementTagNameMap[K] => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

export const btn = (cls: string, text: string): HTMLButtonElement => {
  const b = el('button', cls, text);
  b.type = 'button';
  return b;
};

export const msgOf = (err: unknown): string =>
  err instanceof Error ? err.message : String(err || '未知错误');

/** 弹窗打开时被降级的底页主按钮（关窗按原 className 精确还原）。 */
const demotedBy = new WeakMap<HTMLElement, Array<{ node: HTMLElement; cls: string }>>();

export function openModal(scene: HTMLElement, opts: ModalOptions): ModalHandle {
  const mask = el('div', 'ms-set2-mask');
  const box = el('div', 'ms-set2-modal');
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  const body = el('div', 'ms-set2-modal-body');
  const acts = el('div', 'ms-set2-modal-acts');
  const cancel = btn('btn', opts.cancelLabel ?? '取消');
  const ok = btn('btn btn-primary ms-set2-modal-ok', opts.confirmLabel);
  acts.append(cancel, ok);
  box.append(el('h3', 'ms-set2-modal-title', opts.title), body, acts);
  mask.append(box);
  scene.append(mask);

  // 底页主按钮降级：className 是唯一可变面（不碰 hidden/disabled，语义零变）
  const demoted = Array.from(scene.querySelectorAll<HTMLElement>('.btn-primary'))
    .filter((node) => node !== ok && !mask.contains(node))
    .map((node) => ({ node, cls: node.className }));
  for (const { node } of demoted) {
    node.className = node.className.split(/\s+/).filter((c) => c && c !== 'btn-primary').join(' ');
  }
  demotedBy.set(mask, demoted);

  let closed = false;
  const cleanup = opts.build(body);
  const close = (): void => {
    if (closed) return;
    closed = true;
    mask.remove();
    for (const { node, cls } of demotedBy.get(mask) ?? []) node.className = cls;
    demotedBy.delete(mask);
    if (typeof cleanup === 'function') cleanup();
  };
  cancel.addEventListener('click', close);
  mask.addEventListener('click', (ev) => {
    // 只有点在遮罩本身才关（冒泡到 mask 的弹窗内点击不算）
    if (ev.target === mask) close();
  });
  ok.addEventListener('click', () => {
    if (closed) return;
    ok.disabled = true;
    Promise.resolve()
      .then(() => opts.onConfirm())
      .then(() => close())
      .catch(() => {
        if (!closed) ok.disabled = false;
      });
  });
  return { root: mask, close };
}
