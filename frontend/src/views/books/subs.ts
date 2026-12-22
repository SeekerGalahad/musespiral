/**
 * `#books` 订阅管理面板（列表 / 新增 / 刷新 / 删除 / 打开二级懒加载导入弹窗）。
 */

import { askDialogConfirm } from '../../core/dialogs';
import { escHtml, showToast } from '../../core/dom';
import type { BooksApiClient, BookSourceSub } from './api';

export interface SubsCallbacks {
  api: BooksApiClient;
  onRefresh: () => Promise<void>;
  onOpenImportModal: () => void;
}

function confirmDeleteSub(url: string): Promise<boolean> {
  return askDialogConfirm({
    title: '删除书源订阅',
    message: `确定删除订阅「${url}」？`,
    confirmText: '删除',
  });
}

export function renderSubsHtml(
  subs: readonly BookSourceSub[],
  state: { loading: boolean; error: string },
): string {
  const header =
    `<div class="ms-bk2-subs-head">` +
    `<div class="ms-bk2-subs-form">` +
    `<input class="input ms-bk2-sub-url" type="url" data-bk2-sub-url placeholder="订阅 JSON 地址（http(s)://…）" aria-label="订阅地址">` +
    `<input class="input ms-bk2-sub-int" type="number" min="1" max="720" value="24" data-bk2-sub-interval aria-label="更新间隔小时" title="自动更新间隔（小时）">` +
    `<label class="ms-bk2-chk"><input type="checkbox" checked data-bk2-sub-silent> 静默更新</label>` +
    `<button type="button" class="btn btn-primary" data-bk2-sub-add>添加订阅</button>` +
    `</div>` +
    `<button type="button" class="btn" data-bk2-open-import>导入书源（粘贴 / URL / 文件）</button>` +
    `</div>`;

  if (state.loading && subs.length === 0) {
    return `${header}<div class="ms-bk2-hint">正在加载订阅列表…</div>`;
  }
  if (state.error && subs.length === 0) {
    return (
      `${header}<div class="ms-bk2-err" role="alert">` +
      `<p>订阅列表加载失败：${escHtml(state.error)}</p>` +
      `<button type="button" class="btn" data-bk2-sub-retry>重试</button>` +
      `</div>`
    );
  }
  if (subs.length === 0) {
    return (
      `${header}<div class="ms-bk2-empty">` +
      `<div class="ms-bk2-empty-t">暂无书源订阅</div>` +
      `<p class="ms-bk2-hint">可粘贴订阅地址自动更新，或点击右上角「导入书源」一次性导入 JSON 书源。</p>` +
      `</div>`
    );
  }

  const rows = subs
    .map((s) => {
      const errHtml = s.last_error
        ? `<span class="badge fail" title="${escHtml(s.last_error)}">异常</span>`
        : '<span class="badge pass">正常</span>';
      return (
        `<tr>` +
        `<td class="ms-bk2-sub-u" title="${escHtml(s.url)}">${escHtml(s.name || s.url)}</td>` +
        `<td>${Number(s.count) || 0}</td>` +
        `<td>${Number(s.update_interval_h) || 24}h${s.silent_update ? ' · 静默' : ''}</td>` +
        `<td>${errHtml}</td>` +
        `<td class="ms-bk2-sub-ops">` +
        `<button type="button" class="btn" data-bk2-sub-act="refresh" data-url="${escHtml(s.url)}">刷新</button>` +
        `<button type="button" class="btn btn-ghost is-danger" data-bk2-sub-act="del" data-url="${escHtml(s.url)}">删除</button>` +
        `</td>` +
        `</tr>`
      );
    })
    .join('');

  return (
    `${header}` +
    `<div class="ms-bk2-table-wrap">` +
    `<table class="ms-bk2-table">` +
    `<thead><tr><th>订阅地址</th><th>书源数</th><th>策略</th><th>状态</th><th>操作</th></tr></thead>` +
    `<tbody>${rows}</tbody>` +
    `</table>` +
    `</div>`
  );
}

export async function handleSubsAction(
  container: HTMLElement,
  target: HTMLElement,
  cb: SubsCallbacks,
): Promise<boolean> {
  if (target.closest('[data-bk2-open-import]')) {
    cb.onOpenImportModal();
    return true;
  }
  if (target.closest('[data-bk2-sub-retry]')) {
    await cb.onRefresh();
    return true;
  }
  if (target.closest('[data-bk2-sub-add]')) {
    const urlInput = container.querySelector<HTMLInputElement>('[data-bk2-sub-url]');
    const intInput = container.querySelector<HTMLInputElement>('[data-bk2-sub-interval]');
    const silentInput = container.querySelector<HTMLInputElement>('[data-bk2-sub-silent]');
    const url = (urlInput?.value || '').trim();
    if (!/^https?:\/\//i.test(url)) {
      showToast('请输入以 http(s):// 开头的订阅地址', 'err');
      return true;
    }
    const interval = Math.max(1, Number(intInput?.value) || 24);
    const silent = Boolean(silentInput?.checked);
    const btn = target.closest<HTMLButtonElement>('[data-bk2-sub-add]');
    if (btn) btn.disabled = true;
    try {
      await cb.api.addSub({ url, update_interval_h: interval, silent_update: silent });
      if (urlInput) urlInput.value = '';
      showToast('订阅已添加', 'ok');
      await cb.onRefresh();
    } catch (err) {
      showToast(`添加失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
    return true;
  }

  const actBtn = target.closest<HTMLElement>('[data-bk2-sub-act]');
  if (!actBtn) return false;
  const act = actBtn.getAttribute('data-bk2-sub-act');
  const url = actBtn.getAttribute('data-url') || '';
  if (!url) return true;

  if (act === 'refresh') {
    (actBtn as HTMLButtonElement).disabled = true;
    try {
      const res = await cb.api.refreshSub(url);
      showToast(`已刷新订阅${typeof res.count === 'number' ? `（${res.count} 个书源）` : ''}`, 'ok');
      await cb.onRefresh();
    } catch (err) {
      showToast(`刷新失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      (actBtn as HTMLButtonElement).disabled = false;
    }
  } else if (act === 'del') {
    const ok = await confirmDeleteSub(url);
    if (!ok) return true;
    try {
      await cb.api.deleteSub(url);
      showToast('已删除订阅', 'ok');
      await cb.onRefresh();
    } catch (err) {
      showToast(`删除失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }
  return true;
}
