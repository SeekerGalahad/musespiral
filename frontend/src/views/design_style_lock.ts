/**
 * B3-S2 系列视觉锚点 `style_lock` 客户端（正典=WaveB3 §3.1.1 / §3.5.2-2 / §四 B3-S2）。
 *
 * 为什么独立成块：`design_workbench.ts` 已背五模式壳与面板宿主（单文件 ≤400 行红线，
 * 总览 §四.2）——纯函数 + 请求面 + 锚点条 DOM 放这里，壳只 import 一个 `mountStyleLockBar`。
 *
 * 口径 100% 对齐后端 `core/visual/cards/deck_style.py::normalize_style_lock`：
 * theme ≤32 字（缺省 `lapis`）/ color_slot 严守服务端色槽白名单 / ref_material_id 12 位
 * 小写十六进制 / prompt_prefix strip 后 ≤300 字。
 */
import { getJSON, postJSON, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import {
  bindBrandKitControls,
  renderBrandKitCreatorHtml,
  renderBrandKitSelectorHtml,
  type BrandKitOption,
} from './design_brand_kit';

export type { BrandKitOption } from './design_brand_kit';

export interface StyleLock {
  theme?: string;
  color_slot?: string | null;
  ref_material_id?: string | null;
  prompt_prefix?: string;
  locked_at?: string;
}

export const DEFAULT_STYLE_THEME = 'lapis';
export const STYLE_LOCK_THEME_MAX = 32;
export const STYLE_LOCK_PREFIX_MAX = 300;

export interface StyleLockDraft {
  theme: string;
  color_slot: string;
  ref_material_id: string;
  prompt_prefix: string;
}

/** 一份 `style_lock` 是否真的锁了东西（服务端未锁定恒给 null；空对象防御为未锁定）。 */
export function hasStyleLock(lock: StyleLock | null | undefined): boolean {
  if (!lock || typeof lock !== 'object') return false;
  return Boolean(
    String(lock.theme ?? '').trim() ||
      String(lock.color_slot ?? '').trim() ||
      String(lock.ref_material_id ?? '').trim() ||
      String(lock.prompt_prefix ?? '').trim(),
  );
}

export const styleLockSummary = (lock: StyleLock | null | undefined): string => {
  if (!hasStyleLock(lock)) return '未锁定';
  const l = lock as StyleLock;
  const bits: string[] = [String(l.theme || DEFAULT_STYLE_THEME)];
  if (l.color_slot) bits.push(`色槽 ${l.color_slot}`);
  if (l.ref_material_id) bits.push(`参考图 ${l.ref_material_id}`);
  const prefix = String(l.prompt_prefix ?? '').trim();
  if (prefix) bits.push(`前缀 ${prefix.length} 字`);
  return bits.join(' · ');
};

/** 已锁定风格前缀拼进修图/生图提示词（B3-S3 对比台与视频台共用；空前缀原样返回）。 */
export function withStylePrefix(prompt: string, lock?: StyleLock | null): string {
  const body = String(prompt ?? '').trim();
  const prefix = String(lock?.prompt_prefix ?? '').trim();
  if (!prefix) return body;
  if (body.startsWith(prefix)) return body;
  return body ? `${prefix}，${body}` : prefix;
}

/** 表单草稿 → 后端 `style_lock` 载荷；四字段全空 = 清除（返回 null）。 */
export function buildStyleLockPayload(draft: StyleLockDraft): StyleLock | null {
  const theme = String(draft.theme ?? '').trim();
  const color_slot = String(draft.color_slot ?? '').trim();
  const ref_material_id = String(draft.ref_material_id ?? '').trim();
  const prompt_prefix = String(draft.prompt_prefix ?? '').trim();
  if (!theme && !color_slot && !ref_material_id && !prompt_prefix) return null;
  return {
    theme: (theme || DEFAULT_STYLE_THEME).slice(0, STYLE_LOCK_THEME_MAX),
    color_slot: color_slot || null,
    ref_material_id: ref_material_id || null,
    prompt_prefix: prompt_prefix.slice(0, STYLE_LOCK_PREFIX_MAX),
  };
}

/**
 * `#design` Deck Grid「生成/重建大纲」的 build 参数（#27 最小真贯通）。
 *
 * 现役 `runDeckAction` 只发 `{mode:'deterministic'}`——服务端 `style_lock=None` 读作
 * 「沿用旧锁」，但**设计稿侧**锚点（design.json）不会被 deck 重建读到，故重建会把
 * 系列主题退回缺省 `lapis`（实测缺口）。把锚点的 `theme`/`style_lock` 带入 build：
 *   - 无锁 → `{}`（服务端沿用旧锁，不误清）；
 *   - 有锁 → 透传 theme + 整锁（`resolve_style_lock_merge` 令 `effective_theme=theme`）。
 */
export function deckBuildParams(
  lock: StyleLock | null | undefined,
): Record<string, unknown> {
  const theme = String(lock?.theme ?? '').trim();
  if (!theme) return {};
  return { theme, style_lock: lock };
}

/** 两侧读面合并（设计稿优先；两侧都没有 → null）。 */
export function pickStyleLock(
  designLock?: StyleLock | null,
  deckLock?: StyleLock | null,
): StyleLock | null {
  if (hasStyleLock(designLock)) return designLock as StyleLock;
  if (hasStyleLock(deckLock)) return deckLock as StyleLock;
  return null;
}

export interface StyleLockState {
  lock: StyleLock | null;
  source: 'design' | 'deck' | 'none';
}

/** 读面：`GET /api/visual/design?optional=1` + `GET /api/xhs_deck`（无稿静默为 null，零 404 探测噪音）。 */
export async function loadStyleLock(
  article: string,
  opts: RequestOptions = {},
): Promise<StyleLockState> {
  const rel = String(article ?? '').trim();
  if (!rel) return { lock: null, source: 'none' };
  const q = `article=${encodeURIComponent(rel)}`;
  const [design, deck] = await Promise.all([
    getJSON<{ style_lock?: StyleLock | null }>(`/api/visual/design?${q}&optional=1`, opts).catch(() => null),
    getJSON<{ style_lock?: StyleLock | null }>(`/api/xhs_deck?${q}`, opts).catch(() => null),
  ]);
  const lock = pickStyleLock(design?.style_lock, deck?.style_lock);
  if (!lock) return { lock: null, source: 'none' };
  return { lock, source: hasStyleLock(design?.style_lock) ? 'design' : 'deck' };
}

interface DesignReplay {
  kind?: string;
  template?: string;
  params?: Record<string, unknown>;
  params_overrides?: Record<string, unknown>;
  preset_id?: string | null;
  spec?: string;
  svg?: string;
  background?: unknown;
  elements?: unknown[];
}

export interface StyleLockSaveResult {
  source: 'design' | 'deck';
  lock: StyleLock | null;
}

/**
 * 写面：设计稿存在 → `POST /api/visual/save`（回填 design 字段，只换 `style_lock`）；
 * 否则 → `POST /api/xhs_deck/build`。**deck 侧清除必须发 `{}`**——服务端把 `null`
 * 读作「沿用旧锁」，`{}` / `{"clear":true}` 才是显式清除（`resolve_style_lock_merge`）。
 */
export async function saveStyleLock(
  article: string,
  lock: StyleLock | null,
  opts: RequestOptions = {},
): Promise<StyleLockSaveResult> {
  const rel = String(article ?? '').trim();
  if (!rel) throw new Error('先选择文章');
  const design = await getJSON<DesignReplay>(
    `/api/visual/design?article=${encodeURIComponent(rel)}&optional=1`,
    opts,
  ).catch(() => null);
  if (design && design.kind && design.template) {
    const res = await postJSON<{ style_lock?: StyleLock | null }>(
      '/api/visual/save',
      {
        confirm: true,
        article: rel,
        kind: design.kind,
        template: design.template,
        params: design.params ?? {},
        params_overrides: design.params_overrides ?? {},
        preset_id: design.preset_id ?? null,
        spec: design.spec,
        svg: design.svg,
        background: design.background ?? null,
        elements: design.elements ?? [],
        style_lock: lock,
      },
      opts,
    );
    return { source: 'design', lock: res.style_lock ?? lock };
  }
  const res = await postJSON<{ style_lock?: StyleLock | null }>(
    '/api/xhs_deck/build',
    { confirm: true, article: rel, mode: 'deterministic', style_lock: lock ?? {} },
    opts,
  );
  return { source: 'deck', lock: res.style_lock ?? null };
}

export interface StyleLockOptions {
  slots: string[];
  materials: Array<{ id: string; label: string }>;
  kits?: BrandKitOption[];
  defaultKitId?: string;
}

/** 锚点候选：色槽取 `/api/visual/templates`，参考素材取 `/api/materials`，品牌包取 `/api/brand_kits`。 */
export async function fetchStyleLockOptions(
  opts: RequestOptions = {},
): Promise<StyleLockOptions> {
  const [tpl, mats, bk] = await Promise.all([
    getJSON<{ items?: Array<{ color_slots?: string[] }>; slot_hexes?: Record<string, string> }>(
      '/api/visual/templates',
      opts,
    ).catch(() => null),
    getJSON<{ items?: Array<{ id?: string; title?: string }> }>(
      '/api/materials?type=image&limit=60',
      opts,
    ).catch(() => null),
    getJSON<{
      default_id?: string;
      kits?: Array<{ id?: string; name?: string; theme?: string; style_ref_material_ids?: string[] }>;
    }>(
      '/api/brand_kits',
      opts,
    ).catch(() => null),
  ]);
  const slots = tpl?.items?.[0]?.color_slots ?? Object.keys(tpl?.slot_hexes ?? {});
  const materials = (mats?.items ?? [])
    .filter((m) => m && m.id)
    .map((m) => ({ id: String(m.id), label: String(m.title || m.id) }));
  const kits = (bk?.kits ?? [])
    .filter((k) => k && k.id)
    .map((k) => ({
      id: String(k.id),
      name: String(k.name || k.id),
      theme: String(k.theme || DEFAULT_STYLE_THEME),
      ref_material_id: String(k.style_ref_material_ids?.[0] || ''),
    }));
  return { slots, materials, kits, defaultKitId: String(bk?.default_id || '') };
}

// ── 锚点条 DOM（紧凑条，展开后是可保存的表单）─────────────────────────

export interface StyleLockBarHandle {
  refresh: () => Promise<void>;
  destroy: () => void;
}

const q = <T extends Element = HTMLElement>(sel: string): T | null =>
  typeof document === 'undefined' ? null : document.querySelector<T>(sel);

/** 当前文章：`#dv-art` 选中项优先（classic 编辑器同源），回落 `state.detailPath`。 */
export function currentDesignArticle(): string {
  const fromSel = String(q<HTMLSelectElement>('#dv-art')?.value ?? '').trim();
  if (fromSel) return fromSel;
  const st = typeof window === 'undefined'
    ? undefined
    : (window as unknown as { state?: { detailPath?: string } }).state;
  return String(st?.detailPath ?? '').trim();
}

/** 锚点条 DOM（插在模式条之后；`hidden` 的展开体默认收起）。 */
export function renderStyleLockBar(): HTMLElement {
  const bar = document.createElement('div');
  bar.id = 'dv-style-lock-bar';
  bar.className = 'dv-wb-lock';
  bar.innerHTML = `
    <button type="button" class="dv-wb-lock-toggle" data-dv-lock="toggle" aria-expanded="false">
      🎨 系列视觉锚点 <span class="dv-wb-lock-state" data-dv-lock="state">未锁定</span>
    </button>
    <div class="dv-wb-lock-body" data-dv-lock="body" hidden>
      ${renderBrandKitSelectorHtml()}
      <label class="dv-wb-field"><span>主题</span>
        <input class="input" data-dv-lock="theme" maxlength="${STYLE_LOCK_THEME_MAX}" placeholder="${DEFAULT_STYLE_THEME}" aria-label="系列主题"></label>
      <label class="dv-wb-field"><span>主题色槽</span>
        <select class="input" data-dv-lock="slot" aria-label="锁定主题色槽"><option value="">不锁定</option></select></label>
      <label class="dv-wb-field"><span>参考素材</span>
        <select class="input" data-dv-lock="ref" aria-label="参考素材"><option value="">不锁定</option></select></label>
      <label class="dv-wb-field dv-wb-grow"><span>风格前缀</span>
        <input class="input" data-dv-lock="prefix" maxlength="${STYLE_LOCK_PREFIX_MAX}" placeholder="如：胶片暖调，极简留白，主体居中" aria-label="风格提示词前缀"></label>
      <div class="action-row dv-wb-lock-acts">
        <span class="muted dv-wb-lock-note" data-dv-lock="note"></span>
        <button class="btn btn-primary" type="button" data-dv-lock="save">保存锚点</button>
        <button class="btn" type="button" data-dv-lock="clear">解除锁定</button>
      </div>
      ${renderBrandKitCreatorHtml()}
    </div>`;
  return bar;
}

/** 绑定锚点条：读面回填、保存/解除走 `saveStyleLock`，品牌包 CRUD 委派给 `design_brand_kit.ts`。 */
export function bindStyleLockBar(bar: HTMLElement): StyleLockBarHandle {
  const el = <T extends Element = HTMLElement>(key: string): T | null =>
    bar.querySelector<T>(`[data-dv-lock="${key}"]`);
  const toggle = el<HTMLButtonElement>('toggle');
  const body = el('body');
  const stateEl = el('state');
  const themeEl = el<HTMLInputElement>('theme');
  const slotEl = el<HTMLSelectElement>('slot');
  const refEl = el<HTMLSelectElement>('ref');
  const prefixEl = el<HTMLInputElement>('prefix');
  const noteEl = el('note');
  const saveBtn = el<HTMLButtonElement>('save');
  const clearBtn = el<HTMLButtonElement>('clear');
  let filled = false;

  const fill = (lock: StyleLock | null): void => {
    if (stateEl) stateEl.textContent = styleLockSummary(lock);
    if (themeEl) themeEl.value = String(lock?.theme ?? '');
    if (slotEl) slotEl.value = String(lock?.color_slot ?? '');
    if (refEl) refEl.value = String(lock?.ref_material_id ?? '');
    if (prefixEl) prefixEl.value = String(lock?.prompt_prefix ?? '');
    if (noteEl) noteEl.textContent = lock?.locked_at ? `锁定于 ${String(lock.locked_at)}` : '';
  };

  const fillOptions = async (): Promise<void> => {
    const opts = await fetchStyleLockOptions();
    brandKitPanel.update(opts.kits ?? [], String(opts.defaultKitId || ''));
    if (slotEl) {
      slotEl.innerHTML = '<option value="">不锁定</option>' +
        opts.slots.map((s) => `<option value="${escHtml(s)}">${escHtml(s)}</option>`).join('');
    }
    if (refEl) {
      refEl.innerHTML = '<option value="">不锁定</option>' +
        opts.materials.map((m) => `<option value="${escHtml(m.id)}">${escHtml(m.label)}</option>`).join('');
    }
    filled = true;
  };

  const brandKitPanel = bindBrandKitControls(bar, {
    onApplyKit: (k) => {
      if (themeEl) themeEl.value = k.theme;
      if (refEl && k.ref_material_id) refEl.value = k.ref_material_id;
    },
    onReloadOptions: fillOptions,
  });

  const draft = (): StyleLockDraft => ({
    theme: themeEl?.value ?? '',
    color_slot: slotEl?.value ?? '',
    ref_material_id: refEl?.value ?? '',
    prompt_prefix: prefixEl?.value ?? '',
  });

  const persist = async (lock: StyleLock | null, okText: string): Promise<void> => {
    const article = currentDesignArticle();
    if (!article) {
      showToast('先选择文章（右上文章下拉）', 'err');
      return;
    }
    if (saveBtn) saveBtn.disabled = true;
    if (clearBtn) clearBtn.disabled = true;
    try {
      const res = await saveStyleLock(article, lock);
      fill(res.lock);
      showToast(`${okText}（写入 ${res.source === 'design' ? '设计稿' : '多页图卡'}）`, 'ok');
    } catch (err) {
      showToast(`锚点保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (saveBtn) saveBtn.disabled = false;
      if (clearBtn) clearBtn.disabled = false;
    }
  };

  toggle?.addEventListener('click', () => {
    const open = body?.hidden ?? true;
    if (body) body.hidden = !open;
    toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
  });
  saveBtn?.addEventListener('click', () => void persist(buildStyleLockPayload(draft()), '锚点已保存'));
  clearBtn?.addEventListener('click', () => void persist(null, '已解除锁定'));

  return {
    refresh: async () => {
      if (!filled) await fillOptions();
      const { lock } = await loadStyleLock(currentDesignArticle());
      fill(lock);
    },
    destroy: () => {
      bar.querySelector('[data-dv-lock="toggle"]')?.replaceWith(document.createElement('i'));
    },
  };
}

// ── 兼容别名（壳与测试用原名）────────────────────────────────────────

export const renderStyleBar = renderStyleLockBar;
export const bindStyleBar = bindStyleLockBar;
