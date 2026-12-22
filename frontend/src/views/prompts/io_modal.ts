/**
 * `#prompts` 导入 / 导出 / 模板种子弹窗。
 * 遵循弹窗卫生契约：Esc、遮罩点击与 hashchange 路由切换均自动关闭并解绑监听。
 */

import { escHtml, showToast } from '../../core/dom';
import type { PromptsApiClient } from './api';
import { buildExportFilename, findDuplicateIds } from './store';

export interface PromptsIoModalOptions {
  api: PromptsApiClient;
  existingIds: Set<string>;
  onChanged: () => Promise<void> | void;
}

export function openPromptsIoModal(opts: PromptsIoModalOptions): void {
  if (typeof document === 'undefined') return;

  // 防止重复弹窗
  document.querySelector('.ms-pm2-io-overlay')?.remove();

  const overlay = document.createElement('div');
  overlay.className = 'ms-pm2-io-overlay';
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.setAttribute('aria-label', '提示词导入导出与模板');

  overlay.innerHTML = `
    <div class="ms-pm2-io-dialog">
      <div class="ms-pm2-io-head">
        <h3>导入 / 导出 / 预置模板</h3>
        <button class="btn btn-sm btn-ghost" type="button" data-io-close aria-label="关闭">✕</button>
      </div>

      <div class="ms-pm2-io-sec">
        <h4>导出全部提示词</h4>
        <p class="action-hint">将当前提示词库完整导出为 JSON 文件，便于备份或跨库迁移。</p>
        <button class="btn" type="button" data-io-export>导出 JSON</button>
      </div>

      <div class="ms-pm2-io-sec">
        <h4>导入提示词 JSON</h4>
        <p class="action-hint">选择之前导出的 JSON 文件（支持 <code>{ items: [...] }</code> 或数组格式）。</p>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <input type="file" accept=".json,application/json" data-io-file />
        </div>
        <div class="ms-pm2-io-conflict" data-io-conflict hidden>
          <p class="action-hint" data-io-dup-msg></p>
          <label class="ms-pm2-radio"><input type="radio" name="pm2-conflict" value="skip" checked /> 跳过重复 ID（保留现有）</label>
          <label class="ms-pm2-radio"><input type="radio" name="pm2-conflict" value="rename" /> 自动重命名 ID（全部导入）</label>
        </div>
        <div style="display:flex;gap:8px;align-items:center;margin-top:8px">
          <button class="btn btn-primary" type="button" data-io-import disabled>开始导入</button>
          <span class="action-hint" data-io-status></span>
        </div>
      </div>

      <div class="ms-pm2-io-sec">
        <h4>预置示例模板</h4>
        <p class="action-hint">导入官方内置的常用图文提示词模板（幂等，已存在不重复覆盖）。</p>
        <button class="btn" type="button" data-io-seed>载入预置模板</button>
      </div>
    </div>
  `;

  let pendingItems: Array<{ id?: unknown }> = [];
  let hasDups = false;

  const close = (): void => {
    window.removeEventListener('keydown', onKey);
    window.removeEventListener('hashchange', close);
    overlay.remove();
  };

  const onKey = (ev: KeyboardEvent): void => {
    if (ev.key === 'Escape') {
      ev.preventDefault();
      close();
    }
  };

  window.addEventListener('keydown', onKey);
  window.addEventListener('hashchange', close);

  overlay.addEventListener('click', (ev) => {
    if (ev.target === overlay || (ev.target as HTMLElement).closest('[data-io-close]')) {
      close();
    }
  });

  const fileInput = overlay.querySelector<HTMLInputElement>('[data-io-file]');
  const importBtn = overlay.querySelector<HTMLButtonElement>('[data-io-import]');
  const statusEl = overlay.querySelector<HTMLElement>('[data-io-status]');
  const conflictBox = overlay.querySelector<HTMLElement>('[data-io-conflict]');
  const dupMsg = overlay.querySelector<HTMLElement>('[data-io-dup-msg]');

  fileInput?.addEventListener('change', async () => {
    pendingItems = [];
    hasDups = false;
    if (importBtn) importBtn.disabled = true;
    if (conflictBox) conflictBox.hidden = true;
    if (statusEl) statusEl.textContent = '';

    const file = fileInput.files?.[0];
    if (!file) return;

    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as unknown;
      const items = Array.isArray(parsed)
        ? parsed
        : parsed && typeof parsed === 'object' && Array.isArray((parsed as { items?: unknown }).items)
          ? ((parsed as { items: unknown[] }).items)
          : parsed &&
              typeof parsed === 'object' &&
              (parsed as { data?: { items?: unknown } }).data &&
              Array.isArray((parsed as { data: { items: unknown[] } }).data.items)
            ? (parsed as { data: { items: unknown[] } }).data.items
            : null;

      if (!items || !items.length) {
        if (statusEl) statusEl.textContent = '文件中未找到可导入的提示词条目';
        return;
      }

      pendingItems = items as Array<{ id?: unknown }>;
      const dups = findDuplicateIds(pendingItems, opts.existingIds);
      hasDups = dups.length > 0;
      if (hasDups && conflictBox && dupMsg) {
        conflictBox.hidden = false;
        dupMsg.innerHTML = `检测到 <strong>${dups.length}</strong> 条与现有库 ID 冲突，请选择处理策略：`;
      }
      if (statusEl) statusEl.textContent = `已解析 ${pendingItems.length} 条记录，准备就绪`;
      if (importBtn) importBtn.disabled = false;
    } catch (err) {
      if (statusEl) {
        statusEl.textContent = `JSON 解析失败：${err instanceof Error ? err.message : String(err)}`;
      }
    }
  });

  const exportBtn = overlay.querySelector<HTMLButtonElement>('[data-io-export]');
  exportBtn?.addEventListener('click', async () => {
    exportBtn.disabled = true;
    try {
      const res = await opts.api.exportAll();
      const payload = res.data ?? { items: [] };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = buildExportFilename();
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      showToast(`已导出 ${(payload.items ?? []).length} 条提示词`, 'ok');
    } catch (err) {
      showToast(`导出失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      exportBtn.disabled = false;
    }
  });

  importBtn?.addEventListener('click', async () => {
    if (!pendingItems.length) return;
    const strategy = hasDups
      ? ((overlay.querySelector<HTMLInputElement>('input[name="pm2-conflict"]:checked')?.value as 'skip' | 'rename') ||
          'skip')
      : 'skip';
    importBtn.disabled = true;
    try {
      const res = await opts.api.importItems(pendingItems, strategy);
      if (res.ok === false || res.error) {
        throw new Error(res.error || '导入失败');
      }
      const msg = `导入完成：新增 ${res.imported ?? 0} 条${res.skipped ? `，跳过 ${res.skipped} 条` : ''}`;
      showToast(msg, 'ok');
      await opts.onChanged();
      close();
    } catch (err) {
      showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      importBtn.disabled = false;
    }
  });

  const seedBtn = overlay.querySelector<HTMLButtonElement>('[data-io-seed]');
  seedBtn?.addEventListener('click', async () => {
    seedBtn.disabled = true;
    try {
      const res = await opts.api.seed();
      if (res.ok === false || res.error) {
        throw new Error(res.error || '载入失败');
      }
      const n = Array.isArray(res.added) ? res.added.length : 0;
      showToast(n > 0 ? `已载入 ${n} 条预置模板` : '预置模板已全部存在，无需重复导入', n > 0 ? 'ok' : 'info');
      await opts.onChanged();
      close();
    } catch (err) {
      showToast(`载入模板失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      seedBtn.disabled = false;
    }
  });

  document.body.appendChild(overlay);
  const closeBtn = overlay.querySelector<HTMLButtonElement>('[data-io-close]');
  if (closeBtn) closeBtn.focus();
  // 保持 escHtml 引用以防未用告警（用于未来扩展）
  void escHtml;
}
