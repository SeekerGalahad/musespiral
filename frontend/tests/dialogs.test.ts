import { afterEach, describe, expect, it, vi } from 'vitest';
import { askDialogConfirm, askDialogPrompt } from '../src/core/dialogs';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('core/dialogs', () => {
  it('askDialogConfirm 优先委托全局 window.askConfirm 并补齐默认确认文案', async () => {
    const askConfirm = vi.fn().mockResolvedValue(true);
    vi.stubGlobal('window', { askConfirm });
    const ok = await askDialogConfirm({ title: '删除书目', message: '确认移除？' });
    expect(ok).toBe(true);
    expect(askConfirm).toHaveBeenCalledWith({
      title: '删除书目',
      message: '确认移除？',
      confirmText: '确认',
    });
  });

  it('无全局 window.askConfirm 且无 document 时安全返回 false / null', async () => {
    vi.stubGlobal('window', {});
    vi.stubGlobal('document', undefined);
    expect(await askDialogConfirm({ title: 't', message: 'm' })).toBe(false);
    expect(await askDialogPrompt({ title: 't', placeholder: 'p' })).toBeNull();
  });

  it('askDialogPrompt 支持校验拦截、确定提交与并发打开自动取消前序弹层', async () => {
    const listeners = new Map<string, Set<(ev: unknown) => void>>();
    const makeNode = () => {
      const elListeners = new Map<string, Array<(ev: unknown) => void>>();
      const node = {
        className: '',
        innerHTML: '',
        value: '',
        textContent: '',
        hidden: false,
        removed: false,
        focused: false,
        focus() { this.focused = true; },
        remove() { this.removed = true; },
        addEventListener(type: string, fn: (ev: unknown) => void) {
          const arr = elListeners.get(type) ?? [];
          arr.push(fn);
          elListeners.set(type, arr);
        },
        click() {
          for (const fn of elListeners.get('click') ?? []) fn({ target: node });
        },
      };
      return node;
    };
    const makeEl = () => {
      const inp = makeNode();
      const errEl = { ...makeNode(), hidden: true };
      const okBtn = makeNode();
      const noBtn = makeNode();
      const el = Object.assign(makeNode(), {
        querySelector(sel: string) {
          if (sel === '[data-ms-dlg-in]') return inp;
          if (sel === '[data-ms-dlg-err]') return errEl;
          if (sel === '[data-ms-dlg-ok]') return okBtn;
          if (sel === '[data-ms-dlg-no]') return noBtn;
          return null;
        },
      });
      return { el, inp, errEl, okBtn, noBtn };
    };

    const created: Array<ReturnType<typeof makeEl>> = [];
    vi.stubGlobal('window', {});
    vi.stubGlobal('document', {
      activeElement: null,
      body: { appendChild: vi.fn() },
      createElement: () => {
        const pair = makeEl();
        created.push(pair);
        return pair.el;
      },
      addEventListener(type: string, fn: (ev: unknown) => void) {
        const set = listeners.get(type) ?? new Set();
        set.add(fn);
        listeners.set(type, set);
      },
      removeEventListener(type: string, fn: (ev: unknown) => void) {
        listeners.get(type)?.delete(fn);
      },
    });

    const p1 = askDialogPrompt({ title: '首次', placeholder: '输入' });
    const p2 = askDialogPrompt({
      title: '二次',
      placeholder: '输入',
      validate: (v) => (v.length >= 3 ? null : '至少 3 字'),
    });
    expect(await p1).toBeNull(); // 并发打开自动取消前序弹层
    expect(created[0].el.removed).toBe(true);

    // 校验拦截不关闭
    created[1].inp.value = 'ab';
    created[1].okBtn.click();
    expect(created[1].errEl.hidden).toBe(false);
    expect(created[1].errEl.textContent).toBe('至少 3 字');
    expect(created[1].el.removed).toBe(false);

    // 合法提交并清理
    created[1].inp.value = '  hello  ';
    created[1].okBtn.click();
    expect(await p2).toBe('hello');
    expect(created[1].el.removed).toBe(true);
  });
});
