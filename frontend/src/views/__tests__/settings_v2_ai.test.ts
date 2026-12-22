/**
 * Studio 2.0 Phase 1 · S3 分区 1「AI 算力与预算」Vitest 锁（正典 §6.1 S3 验收 ②④⑥）。
 *
 * 锁死：四类 AI Tab 齐备与切换、每 Tab 单屏 ≤1 主按钮、文本对话档案表/分组下拉/
 * 折叠全部任务/用量条、预设「先预览后确认才写盘」、图像档案独立命名空间、
 * 向量索引显式重建（confirm:true）。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { mountSettingsAiSection } from '../settings_v2_ai';
import { FakeEl, hostEl, installFakeDocument } from './settings_v2_test_dom';
import { fullText, findBtn, flush, makeCtx } from './settings_v2_fixture';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('settings_v2_ai：四类 AI Tab 与预设确认', () => {
  it('四 Tab 齐备；点击切换后只高亮当前 Tab', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('ai-panel');
    const handle = mountSettingsAiSection(host as unknown as HTMLElement, ctx as never);
    await flush();

    const tabs = host.querySelectorAll('[data-ms-set2-tab]');
    expect(tabs.map((t) => t.getAttribute('data-ms-set2-tab'))).toEqual(['chat', 'image', 'vector', 'tts']);
    expect(tabs.map((t) => t.textContent)).toEqual(['文本对话', '图像生成', '向量检索', '语音合成']);

    for (const [i, id] of ['chat', 'image', 'vector', 'tts'].entries()) {
      tabs[i].click();
      const active = host.querySelectorAll('[data-ms-set2-tab]')
        .filter((t) => t.getAttribute('aria-selected') === 'true');
      expect(active.map((t) => t.getAttribute('data-ms-set2-tab'))).toEqual([id]);
      expect(handle.tab()).toBe(id);
    }
    handle.destroy();
  });

  it('每个 Tab 每屏最多 1 个主按钮（朱砂红单屏唯一）', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('ai-panel');
    const handle = mountSettingsAiSection(host as unknown as HTMLElement, ctx as never);
    await flush();
    for (const id of ['chat', 'image', 'vector', 'tts']) {
      host.querySelector(`[data-ms-set2-tab="${id}"]`)?.click();
      expect(host.querySelectorAll('.btn-primary').length).toBeLessThanOrEqual(1);
    }
    handle.destroy();
  });

  it('文本对话渲染档案表（key 三态）+ 分组下拉 + 折叠全部任务路由 + 用量条', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('ai-panel');
    const handle = mountSettingsAiSection(host as unknown as HTMLElement, ctx as never);
    await flush();
    const text = fullText(host);
    expect(text).toContain('cloud-main');
    expect(text).toContain('免凭据·本地');
    expect(host.querySelectorAll('[data-ms-set2-group]').length).toBe(4);
    expect(fullText(host.querySelector('.ms-set2-adv') as FakeEl)).toContain('4 项');
    expect(ctx.api.getJSON).toHaveBeenCalledWith('/api/ai/usage?days=7');
    expect(ctx.api.getJSON).toHaveBeenCalledWith('/api/ai/budget');
    expect(host.querySelectorAll('.ms-set2-table-scroll').length).toBeGreaterThanOrEqual(2);
    const modelCell = host.querySelector('.ms-set2-model') as FakeEl;
    expect(modelCell).toBeTruthy();
    expect(modelCell.getAttribute('title')).toBeTruthy();
    await flush();
    expect(fullText(host.querySelector('.ms-set2-usage') as FakeEl)).toContain('日预算 200 次');
    const pbarName = host.querySelector('.pbar-name') as FakeEl;
    expect(pbarName?.getAttribute('title')).toBe(pbarName?.textContent);
    handle.destroy();
  });

  it('预设按钮只打开预览弹窗，不发 set_routes_batch（未确认不落盘）', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('ai-panel');
    const handle = mountSettingsAiSection(host as unknown as HTMLElement, ctx as never);
    await flush();
    findBtn(host, '本地免费 + 云端主笔').click();
    expect(ctx.openModal).toHaveBeenCalledTimes(1);
    const opts = ctx.openModal.mock.calls[0][0] as unknown as {
      title: string;
      build(b: FakeEl): void;
      onConfirm(): Promise<void>;
    };
    expect(opts.title).toContain('本地免费 + 云端主笔');
    const body = hostEl('modal-body');
    opts.build(body);
    expect(fullText(body)).toContain('将改动');
    expect(body.querySelectorAll('tr').length).toBe(5); // 表头 + 4 场景组
    expect(ctx.postSettingsAi).not.toHaveBeenCalled();

    await opts.onConfirm();
    expect(ctx.postSettingsAi).toHaveBeenCalledWith({
      action: 'set_routes_batch',
      routes: { compose: 'cloud-main', digest: 'local-free', title: 'local-free', book_digest: 'cloud-main' },
    });
    handle.destroy();
  });

  it('分组下拉选档后点主按钮才批量保存', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('ai-panel');
    const handle = mountSettingsAiSection(host as unknown as HTMLElement, ctx as never);
    await flush();
    const sel = host.querySelector('[data-ms-set2-group="bulk_extract"]') as FakeEl;
    sel.value = 'cloud-main';
    for (const fn of sel.listeners.change ?? []) fn();
    findBtn(host, '保存场景路由').click();
    await flush();
    expect(ctx.postSettingsAi).toHaveBeenCalledWith({
      action: 'set_routes_batch', routes: { digest: 'cloud-main' },
    });
    handle.destroy();
  });

  it('图像 Tab 走独立 media 命名空间动作', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('ai-panel');
    const handle = mountSettingsAiSection(host as unknown as HTMLElement, ctx as never);
    await flush();
    host.querySelector('[data-ms-set2-tab="image"]')?.click();
    expect(fullText(host)).toContain('图像生成档案');
    findBtn(host, '新建图像档案').click();
    const opts = ctx.openModal.mock.calls[0][0] as unknown as { onConfirm(): Promise<void>; build(b: FakeEl): void };
    const b = hostEl('modal-body');
    opts.build(b);
    const field = (k: string): FakeEl =>
      b.querySelectorAll('[data-ms-set2-field]').find((f) => f.getAttribute('data-ms-set2-field') === k) as FakeEl;
    field('name').value = 'img2';
    field('base_url').value = 'https://i.example/v1';
    field('model').value = 'm2';
    await opts.onConfirm();
    expect(ctx.postSettingsAi).toHaveBeenCalledWith({
      action: 'save_media_profile', name: 'img2', base_url: 'https://i.example/v1', model: 'm2',
    });
    handle.destroy();
  });

  it('向量 Tab 显式重建索引（confirm:true），静态段零探测', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('ai-panel');
    const handle = mountSettingsAiSection(host as unknown as HTMLElement, ctx as never);
    await flush();
    host.querySelector('[data-ms-set2-tab="vector"]')?.click();
    expect(fullText(host)).toContain('bge-m3');
    findBtn(host, '重建向量索引').click();
    await flush();
    await flush();
    expect(ctx.api.postJSON).toHaveBeenCalledWith('/api/materials/reindex', { confirm: true });
    handle.destroy();
  });
});
