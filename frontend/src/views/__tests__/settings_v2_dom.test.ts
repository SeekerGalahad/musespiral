/**
 * Studio 2.0 Phase 1 · S3 弹窗「单屏唯一朱砂红主按钮」Vitest 锁（正典 §6.1 S3 验收 ⑥）。
 *
 * 锁死：打开弹窗时底页 `.btn-primary` 降级、关闭后按原 className 精确还原；
 * 取消/遮罩关闭、弹窗内点击不关闭；确认异步失败保持打开且按钮恢复可点。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { openModal } from '../settings_v2_dom';
import { FakeEl, hostEl, installFakeDocument } from './settings_v2_test_dom';
import { findBtn, flush } from './settings_v2_fixture';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('settings_v2_dom：单屏最多 1 个朱砂红主按钮', () => {
  it('弹窗打开降级底页主按钮，关闭后精确还原', () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    const primary = hostEl('save-style');
    primary.className = 'btn btn-primary set-save';
    scene.append(primary);

    const modal = openModal(scene as unknown as HTMLElement, {
      title: '确认', confirmLabel: '确认应用', build: () => undefined, onConfirm: () => undefined,
    });
    expect(primary.hasClass('btn-primary')).toBe(false);
    expect(primary.className).toBe('btn set-save');
    expect(scene.querySelectorAll('.btn-primary').length).toBe(1);

    modal.close();
    expect(primary.className).toBe('btn btn-primary set-save');
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(0);
  });

  it('取消键即关闭；点遮罩关闭、点弹窗内不关闭', () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    const modal = openModal(scene as unknown as HTMLElement, {
      title: 't', confirmLabel: 'ok', build: () => undefined, onConfirm: () => undefined,
    });
    const mask = modal.root as unknown as FakeEl;
    (mask.querySelector('.ms-set2-modal') as FakeEl).click();
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(1);
    findBtn(mask, '取消').click();
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(0);

    const again = openModal(scene as unknown as HTMLElement, {
      title: 't', confirmLabel: 'ok', build: () => undefined, onConfirm: () => undefined,
    });
    (again.root as unknown as FakeEl).click();
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(0);
  });

  it('确认键异步失败时弹窗保持打开、按钮恢复可点', async () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    const onConfirm = vi.fn(async () => { throw new Error('400'); });
    const modal = openModal(scene as unknown as HTMLElement, {
      title: 't', confirmLabel: '确认应用', build: () => undefined, onConfirm,
    });
    const ok = findBtn(modal.root as unknown as FakeEl, '确认应用');
    ok.click();
    await flush();
    await flush();
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(ok.disabled).toBe(false);
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(1);
  });

  it('Escape 键可关闭弹窗并恢复焦点（IME 组合态忽略）', () => {
    const doc = installFakeDocument() as unknown as Record<string, unknown>;
    const listeners = new Set<(ev: KeyboardEvent) => void>();
    const focusSpy = vi.fn();
    doc.activeElement = { focus: focusSpy };
    doc.addEventListener = (_t: string, fn: (ev: KeyboardEvent) => void) => listeners.add(fn);
    doc.removeEventListener = (_t: string, fn: (ev: KeyboardEvent) => void) => listeners.delete(fn);

    const scene = hostEl('view-settings');
    openModal(scene as unknown as HTMLElement, {
      title: 't', confirmLabel: '确认', build: () => undefined, onConfirm: () => undefined,
    });
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(1);

    for (const fn of [...listeners]) fn({ key: 'Escape', isComposing: true } as KeyboardEvent);
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(1);

    for (const fn of [...listeners]) fn({ key: 'Escape', isComposing: false } as KeyboardEvent);
    expect(scene.querySelectorAll('.ms-set2-mask').length).toBe(0);
    expect(focusSpy).toHaveBeenCalledTimes(1);
    expect(listeners.size).toBe(0);
  });
});
