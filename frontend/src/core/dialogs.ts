/**
 * 全站共享非原生模态确认/输入对话框（取代 window.confirm / window.prompt）。
 *
 * - 优先复用 Studio 壳全局 `window.askConfirm`（焦点管理与 Esc 链统一）；
 * - 若未挂载壳或需要文本输入，使用 core.css 既有 `.modal-overlay` / `.modal` 骨架自建弹层；
 * - 单值槽位守卫（concurrent abort）与关闭焦点还原，防止重复连点叠加双弹层；
 * - 仅由懒加载视图按需 import，零首屏 app.js 字节开销。
 */

function esc(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

let activeAbort: (() => void) | null = null;

function restoreFocus(el: Element | null): void {
  if (el && typeof (el as HTMLElement).focus === 'function') {
    (el as HTMLElement).focus({ preventScroll: true });
  }
}

export interface ConfirmDialogOptions {
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
}

export function askDialogConfirm(opts: ConfirmDialogOptions): Promise<boolean> {
  const w = typeof window !== 'undefined'
    ? (window as unknown as {
        askConfirm?: (o: { title: string; message: string; confirmText: string }) => Promise<boolean>;
      })
    : null;
  if (w && typeof w.askConfirm === 'function') {
    return w.askConfirm({
      title: opts.title,
      message: opts.message,
      confirmText: opts.confirmText ?? '确认',
    });
  }
  if (typeof document === 'undefined') return Promise.resolve(false);
  if (activeAbort) activeAbort();
  const prevFocus = document.activeElement;
  return new Promise((resolve) => {
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.innerHTML =
      `<div class="modal" role="dialog" aria-modal="true" aria-label="${esc(opts.title)}">` +
      `<h3 class="modal-title">${esc(opts.title)}</h3>` +
      `<p class="modal-message">${esc(opts.message)}</p>` +
      `<div class="modal-actions">` +
      `<button type="button" class="btn" data-ms-dlg-no>${esc(opts.cancelText ?? '取消')}</button>` +
      `<button type="button" class="btn btn-primary" data-ms-dlg-ok>${esc(opts.confirmText ?? '确认')}</button>` +
      `</div></div>`;
    document.body.appendChild(ov);
    let settled = false;
    const finish = (ok: boolean): void => {
      if (settled) return;
      settled = true;
      if (activeAbort === abort) activeAbort = null;
      document.removeEventListener('keydown', onEsc);
      ov.remove();
      restoreFocus(prevFocus);
      resolve(ok);
    };
    const abort = (): void => finish(false);
    activeAbort = abort;
    const onEsc = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') finish(false);
    };
    document.addEventListener('keydown', onEsc);
    ov.addEventListener('click', (e) => {
      if (e.target === ov) finish(false);
    });
    ov.querySelector('[data-ms-dlg-no]')?.addEventListener('click', () => finish(false));
    ov.querySelector<HTMLButtonElement>('[data-ms-dlg-ok]')?.addEventListener('click', () => finish(true));
    ov.querySelector<HTMLButtonElement>('[data-ms-dlg-ok]')?.focus();
  });
}

export interface PromptDialogOptions {
  title: string;
  placeholder: string;
  hint?: string;
  initialValue?: string;
  confirmText?: string;
  cancelText?: string;
  validate?: (val: string) => string | null;
}

export function askDialogPrompt(opts: PromptDialogOptions): Promise<string | null> {
  if (typeof document === 'undefined') return Promise.resolve(null);
  if (activeAbort) activeAbort();
  const prevFocus = document.activeElement;
  return new Promise((resolve) => {
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.innerHTML =
      `<div class="modal" role="dialog" aria-modal="true" aria-label="${esc(opts.title)}">` +
      `<h3 class="modal-title">${esc(opts.title)}</h3>` +
      (opts.hint ? `<p class="modal-message">${esc(opts.hint)}</p>` : '') +
      `<input class="input" data-ms-dlg-in placeholder="${esc(opts.placeholder)}" value="${esc(opts.initialValue ?? '')}" style="width:100%;margin-bottom:8px">` +
      `<p data-ms-dlg-err style="color:var(--crimson);font-size:var(--fs-caption);margin:0 0 8px" hidden></p>` +
      `<div class="modal-actions">` +
      `<button type="button" class="btn" data-ms-dlg-no>${esc(opts.cancelText ?? '取消')}</button>` +
      `<button type="button" class="btn btn-primary" data-ms-dlg-ok>${esc(opts.confirmText ?? '确定')}</button>` +
      `</div></div>`;
    document.body.appendChild(ov);
    const inp = ov.querySelector<HTMLInputElement>('[data-ms-dlg-in]')!;
    const errEl = ov.querySelector<HTMLElement>('[data-ms-dlg-err]')!;
    inp.focus();
    let settled = false;
    const finish = (val: string | null): void => {
      if (settled) return;
      settled = true;
      if (activeAbort === abort) activeAbort = null;
      document.removeEventListener('keydown', onEsc);
      ov.remove();
      restoreFocus(prevFocus);
      resolve(val);
    };
    const abort = (): void => finish(null);
    activeAbort = abort;
    const submit = (): void => {
      const val = inp.value.trim();
      const err = opts.validate ? opts.validate(val) : null;
      if (err) {
        errEl.textContent = err;
        errEl.hidden = false;
        inp.focus();
        return;
      }
      finish(val);
    };
    const onEsc = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') finish(null);
    };
    document.addEventListener('keydown', onEsc);
    ov.addEventListener('click', (e) => {
      if (e.target === ov) finish(null);
    });
    inp.addEventListener('keydown', (e) => {
      if (!e.isComposing && e.key === 'Enter') {
        e.preventDefault();
        submit();
      }
    });
    ov.querySelector('[data-ms-dlg-no]')?.addEventListener('click', () => finish(null));
    ov.querySelector('[data-ms-dlg-ok]')?.addEventListener('click', submit);
  });
}
