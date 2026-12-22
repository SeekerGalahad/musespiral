/**
 * `#design` 品牌包（Brand Kit）CRUD 面板（Phase 5A · DEF-02）。
 *
 * 从 `design_style_lock.ts` 拆出以严守单文件 ≤400 行红线，补齐设为默认、
 * 删除（经二次确认弹窗）、主题色选择与「保存并设为默认」全套写面。
 */
import { postJSON, type RequestOptions } from '../core/api';
import { askDialogConfirm } from '../core/dialogs';
import { escHtml, showToast } from '../core/dom';

export interface BrandKitOption {
  id: string;
  name: string;
  theme: string;
  ref_material_id: string;
}

export const BRAND_KIT_THEMES: ReadonlyArray<{ id: string; label: string }> = [
  { id: 'lapis', label: '青金 lapis' },
  { id: 'vermilion', label: '朱砂 vermilion' },
  { id: 'jade', label: '青玉 jade' },
  { id: 'amber', label: '琥珀 amber' },
  { id: 'slate', label: '岩灰 slate' },
  { id: 'ink', label: '墨黑 ink' },
];

export interface BrandKitDraft {
  id: string;
  name: string;
  theme: string;
  bg: string;
  surface: string;
  ink: string;
  accent: string;
  watermark: string;
  isDefault: boolean;
}

export function slugifyBrandKitId(rawId: string, name: string): string {
  const explicit = String(rawId || '').trim().toLowerCase();
  if (explicit) return explicit;
  const ascii = String(name || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return ascii || `kit-${Date.now().toString(36).slice(-4)}`;
}

export function buildSaveBrandKitPayload(draft: BrandKitDraft): Record<string, unknown> {
  const name = String(draft.name || '').trim();
  const id = slugifyBrandKitId(draft.id, name);
  const theme = String(draft.theme || 'lapis').trim() || 'lapis';
  return {
    confirm: true,
    action: 'save',
    kit: {
      id,
      name,
      theme,
      palette: {
        bg: String(draft.bg || '').trim(),
        surface: String(draft.surface || '').trim(),
        ink: String(draft.ink || '').trim(),
        accent: String(draft.accent || '').trim(),
      },
      watermark: String(draft.watermark || '').trim(),
      is_default: Boolean(draft.isDefault),
    },
  };
}

export function buildSetDefaultBrandKitPayload(id: string): Record<string, unknown> {
  return { confirm: true, action: 'set_default', id: String(id || '').trim().toLowerCase() };
}

export function buildDeleteBrandKitPayload(id: string): Record<string, unknown> {
  return { confirm: true, action: 'delete', id: String(id || '').trim().toLowerCase() };
}

export function renderBrandKitSelectorHtml(): string {
  return `
      <label class="dv-wb-field"><span>品牌包</span>
        <select class="input" data-dv-lock="kit" aria-label="套用品牌包"><option value="">手动配置</option></select></label>
      <span class="muted" data-dv-lock="default-kit" hidden></span>
      <button class="btn" type="button" data-dv-lock="kit-set-default" disabled>设为默认</button>
      <button class="btn" type="button" data-dv-lock="kit-delete" disabled>删除</button>`;
}

export function renderBrandKitCreatorHtml(): string {
  const themeOpts = BRAND_KIT_THEMES.map(
    (t) => `<option value="${t.id}">${escHtml(t.label)}</option>`,
  ).join('');
  return `
      <details class="dv-wb-kit-new" data-dv-lock="kit-new">
        <summary>＋ 新建品牌包</summary>
        <div class="action-row" style="flex-wrap:wrap;gap:6px;margin-top:6px">
          <input class="input" data-dv-lock="kit-name" placeholder="名称（如 深海暖橙）" maxlength="40" style="width:160px">
          <input class="input" data-dv-lock="kit-id" placeholder="id（小写英文/连字符）" maxlength="48" style="width:150px">
          <select class="input" data-dv-lock="kit-theme" aria-label="品牌包主题" style="width:120px">${themeOpts}</select>
          <input class="input" data-dv-lock="kit-bg" placeholder="背景 #1B263B" value="#FAF7F2" style="width:110px">
          <input class="input" data-dv-lock="kit-surface" placeholder="表面 #24344D" value="#FFFFFF" style="width:110px">
          <input class="input" data-dv-lock="kit-ink" placeholder="正文 #F4F1DE" value="#1D1B18" style="width:110px">
          <input class="input" data-dv-lock="kit-accent" placeholder="强调 #E07A5F" value="#C84B31" style="width:110px">
          <input class="input" data-dv-lock="kit-watermark" placeholder="水印（≤40 字）" maxlength="40" style="width:130px">
          <label class="dv-wb-field" style="flex-direction:row;align-items:center;gap:4px">
            <input type="checkbox" data-dv-lock="kit-default"><span>设为默认</span></label>
          <button class="btn" type="button" data-dv-lock="kit-save">保存品牌包</button>
        </div>
      </details>`;
}

export interface BrandKitBindCallbacks {
  onApplyKit: (kit: BrandKitOption) => void;
  onReloadOptions: () => Promise<void>;
  reqOpts?: RequestOptions;
}

export interface BrandKitPanelHandle {
  update: (kits: BrandKitOption[], defaultKitId: string) => void;
}

export function bindBrandKitControls(
  bar: HTMLElement,
  cb: BrandKitBindCallbacks,
): BrandKitPanelHandle {
  const el = <T extends Element = HTMLElement>(key: string): T | null =>
    bar.querySelector<T>(`[data-dv-lock="${key}"]`);
  const kitEl = el<HTMLSelectElement>('kit');
  const defaultKitEl = el<HTMLElement>('default-kit');
  const setDefaultBtn = el<HTMLButtonElement>('kit-set-default');
  const deleteBtn = el<HTMLButtonElement>('kit-delete');
  const saveKitBtn = el<HTMLButtonElement>('kit-save');

  let kitsCache: BrandKitOption[] = [];
  let defaultKitId = '';

  const syncButtons = (): void => {
    const cur = String(kitEl?.value || '').trim();
    if (setDefaultBtn) setDefaultBtn.disabled = !cur || cur === defaultKitId;
    if (deleteBtn) deleteBtn.disabled = !cur || kitsCache.length <= 1;
  };

  const update = (kits: BrandKitOption[], nextDefaultId: string): void => {
    kitsCache = kits;
    defaultKitId = String(nextDefaultId || '');
    const prev = String(kitEl?.value || '').trim();
    if (kitEl) {
      kitEl.innerHTML = '<option value="">手动配置</option>' +
        kitsCache.map((k) => {
          const mark = k.id === defaultKitId ? '（默认）' : '';
          return `<option value="${escHtml(k.id)}">${escHtml(k.name)}${mark}</option>`;
        }).join('');
      if (prev && kitsCache.some((k) => k.id === prev)) kitEl.value = prev;
      else if (defaultKitId) kitEl.value = defaultKitId;
    }
    if (defaultKitEl) {
      const dk = kitsCache.find((k) => k.id === defaultKitId);
      defaultKitEl.textContent = dk ? `默认品牌包：${dk.name}` : '';
      defaultKitEl.hidden = !dk;
    }
    syncButtons();
  };

  kitEl?.addEventListener('change', () => {
    syncButtons();
    const k = kitsCache.find((item) => item.id === kitEl.value);
    if (k) cb.onApplyKit(k);
  });

  setDefaultBtn?.addEventListener('click', () => {
    const id = String(kitEl?.value || '').trim();
    if (!id || id === defaultKitId) return;
    setDefaultBtn.disabled = true;
    void postJSON<{ ok?: boolean }>('/api/brand_kits', buildSetDefaultBrandKitPayload(id), cb.reqOpts)
      .then(async (res) => {
        if (res && res.ok === false) throw new Error('设置默认失败');
        showToast('已设为默认品牌包', 'ok');
        await cb.onReloadOptions();
      })
      .catch((err: unknown) => {
        showToast(`设为默认失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      })
      .finally(() => syncButtons());
  });

  deleteBtn?.addEventListener('click', () => {
    const id = String(kitEl?.value || '').trim();
    const target = kitsCache.find((k) => k.id === id);
    if (!id || !target || kitsCache.length <= 1) return;
    void askDialogConfirm({
      title: '删除品牌包',
      message: `确定删除品牌包「${target.name}」吗？该操作不可撤销（至少保留 1 套默认品牌包）。`,
      confirmText: '确认删除',
    }).then((confirmed) => {
      if (!confirmed) return;
      deleteBtn.disabled = true;
      return postJSON<{ ok?: boolean }>('/api/brand_kits', buildDeleteBrandKitPayload(id), cb.reqOpts)
        .then(async (res) => {
          if (res && res.ok === false) throw new Error('删除失败');
          showToast(`已删除品牌包「${target.name}」`, 'ok');
          if (kitEl) kitEl.value = '';
          await cb.onReloadOptions();
        })
        .catch((err: unknown) => {
          showToast(`删除失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        })
        .finally(() => syncButtons());
    });
  });

  saveKitBtn?.addEventListener('click', () => {
    const val = (key: string): string => String(el<HTMLInputElement>(key)?.value ?? '').trim();
    const payload = buildSaveBrandKitPayload({
      id: val('kit-id'),
      name: val('kit-name'),
      theme: String(el<HTMLSelectElement>('kit-theme')?.value || 'lapis'),
      bg: val('kit-bg'),
      surface: val('kit-surface'),
      ink: val('kit-ink'),
      accent: val('kit-accent'),
      watermark: val('kit-watermark'),
      isDefault: Boolean(el<HTMLInputElement>('kit-default')?.checked),
    });
    const kitObj = payload.kit as { id: string; name: string };
    saveKitBtn.disabled = true;
    void postJSON<{ ok?: boolean }>('/api/brand_kits', payload, cb.reqOpts)
      .then(async (res) => {
        if (res && res.ok === false) throw new Error('保存失败');
        showToast(`品牌包「${kitObj.name}」已保存`, 'ok');
        await cb.onReloadOptions();
        if (kitEl && kitObj.id) {
          kitEl.value = kitObj.id;
          syncButtons();
        }
      })
      .catch((err: unknown) => {
        showToast(`品牌包保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      })
      .finally(() => {
        saveKitBtn.disabled = false;
      });
  });

  return { update };
}
