/**
 * B1-2 安全 DOM / 转义 / Toast 助手（Doc 02 §1.2）。
 *
 * 所有用户输入与外部内容必须经 escHtml 或 textContent 渲染，零 raw innerHTML 注入。
 */

const ESC_MAP: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

export function escHtml(input: unknown): string {
  return String(input ?? '').replace(/[&<>"']/g, (ch) => ESC_MAP[ch] ?? ch);
}

export function qs<T extends Element = HTMLElement>(
  selector: string,
  root: ParentNode | null = typeof document !== 'undefined' ? document : null,
): T | null {
  if (!root || typeof root.querySelector !== 'function') return null;
  return root.querySelector<T>(selector);
}

export function qsa<T extends Element = HTMLElement>(
  selector: string,
  root: ParentNode | null = typeof document !== 'undefined' ? document : null,
): T[] {
  if (!root || typeof root.querySelectorAll !== 'function') return [];
  return Array.from(root.querySelectorAll<T>(selector));
}

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children: Array<Node | string> = [],
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (v === true) {
      node.setAttribute(k, '');
    } else if (k === 'className') {
      node.className = String(v);
    } else {
      node.setAttribute(k, String(v));
    }
  }
  for (const child of children) {
    if (typeof child === 'string') {
      node.appendChild(document.createTextNode(child));
    } else {
      node.appendChild(child);
    }
  }
  return node;
}

export function showToast(message: string, kind: 'info' | 'ok' | 'err' = 'info'): void {
  if (typeof window === 'undefined') return;
  const legacyToast = (window as unknown as { toast?: (m: string, k?: string) => void }).toast;
  if (typeof legacyToast === 'function') {
    legacyToast(message, kind);
    return;
  }
  const host = typeof document !== 'undefined' ? document.getElementById('toast') : null;
  if (host) {
    host.textContent = message;
    host.dataset.kind = kind;
    host.hidden = false;
  }
}
