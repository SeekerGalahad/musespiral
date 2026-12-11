/**
 * B2-S3 `#compose` 专栏去噪 + `#publish` 就绪徽标入口（正典=WaveB2 §3.5.4/§3.5.5，≤220 行）。
 * 100% Vite 懒加载块；**零改动** compose.js / compose.html（40,764B / 8,176B 冻结基线），
 * 一切增强都在既有锚点上就地注入。`ms:view-enter` 反复触发 → 单例 + 只刷新。
 *
 * ① article 去噪（`#view-compose[data-compose-mode=article]` + 折叠 #cm-visual/#cm-illus）；
 * ② 人设选单（`#cm-budget` 上方 → POST /api/compose/novel-summary {action:'persona'}，B2-S1 已建）；
 * ③ 入稿 Toast 附「进入同屏审改台 →」（#article?path=…&tab=editorial）；
 * ④ `#publish` 就绪徽标在兄弟块 `column_publish_readiness.ts`（同 chunk，为守 220 行预算拆出，
 *    同 B2-S2 拆 column_workbench_panels 的先例）。
 *
 * 人设候选只取「当前会话 + 内置 default」：现役 GET /api/settings 无 personas 域，不编造数据面。
 */
import { postJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { mountPublishReadiness } from './column_publish_readiness';
import './column_compose_focus.css';

export type ComposeMode = 'article' | 'novel' | 'none';
export interface ComposeFocusHandle { refresh: () => void; destroy: () => void }
export interface PersonaOption { id: string; label: string }
export type Rec = Record<string, unknown>;

/** core/style/voice.py::DEFAULT_PERSONA_ID（唯一内置人设）。 */
export const DEFAULT_PERSONA_ID = 'default';
export const COMPOSE_MODE_ATTR = 'data-compose-mode';
/** 右栏低频手风琴：article 模式默认折叠（§3.5.4 第 1 条）。 */
export const LOW_FREQ_DETAILS = ['cm-visual', 'cm-illus'] as const;
/** classic `toast(m,k,action)` 的动作键（TS 兜底时无按钮）。 */
export interface ToastAction { label: string; fn: () => void }

export const q = <T extends Element = HTMLElement>(sel: string): T | null =>
  typeof document === 'undefined' ? null : document.querySelector<T>(sel);
interface ClassicState { csd?: Rec; cslug?: string; articles?: unknown[] }
const classic = (): { csd: Rec; cslug: string } => {
  const s = (typeof window === 'undefined' ? {} : (window as unknown as { state?: ClassicState }).state) ?? {};
  return { csd: (s.csd ?? {}) as Rec, cslug: String(s.cslug ?? '') };
};

// ── 纯函数（vitest 锁行为）────────────────────────────────────────────

export const composeModeOf = (kind: unknown): ComposeMode => {
  const k = String(kind ?? '').trim();
  return k === 'article' ? 'article' : k === 'novel' ? 'novel' : 'none';
};

/** novel 会话的封面取材要 #cm-visual，故只对 article 收拢。 */
export const shouldCollapseLowFreq = (mode: ComposeMode): boolean => mode === 'article';

/** 人设候选：空串（跟随档案）→ 当前会话 → 内置 default（去重保序）。 */
export function personaOptions(current = ''): PersonaOption[] {
  const out: PersonaOption[] = [{ id: '', label: '跟随档案人设' }];
  for (const raw of [current, DEFAULT_PERSONA_ID]) {
    const id = String(raw ?? '').trim();
    if (id && !out.some((o) => o.id === id)) out.push({ id, label: id === DEFAULT_PERSONA_ID ? '默认文风' : id });
  }
  return out;
}

/** 同屏审改台深链（入稿 Toast 与发布队列徽标共用一个形状）。 */
export const editorialHref = (article: string): string => {
  const rel = String(article ?? '').trim();
  return rel ? `#article?path=${encodeURIComponent(rel)}&tab=editorial` : '';
};

/** Toast 附动作按钮（classic toast(m,k,action)；TS 兜底只出文案）。 */
export function toastWithAction(message: string, label: string, fn: () => void): void {
  const legacy = (window as unknown as {
    toast?: (m: string, k?: string, a?: ToastAction) => void;
  }).toast;
  if (typeof legacy === 'function') legacy(message, 'ok', { label, fn });
  else showToast(message, 'ok');
}

/** 观察 host 子树变化 → fn；disconnect 压进 cleanups。 */
function observe(sel: string, fn: () => void, cleanups: Array<() => void>): void {
  const host = q(sel);
  if (!host) return;
  const mo = new MutationObserver(fn);
  mo.observe(host, { childList: true, subtree: true });
  cleanups.push(() => mo.disconnect());
}

// ── 挂载（compose / publish 各一单例，重复进入只刷新）──────────────────

let composeHandle: ComposeFocusHandle | null = null;
let publishHandle: ComposeFocusHandle | null = null;
/** 无 DOM 环境（vitest node / SSR）的占位句柄：挂载 no-op，不抛。 */
const NOOP_HANDLE: ComposeFocusHandle = { refresh: () => undefined, destroy: () => undefined };

export function mountColumnFocus(view: string): ComposeFocusHandle | null {
  if (view !== 'compose' && view !== 'publish') return null;
  if (typeof document === 'undefined') return NOOP_HANDLE;
  if (view === 'compose') composeHandle ??= mountComposeFocus();
  else publishHandle ??= mountPublishReadiness();
  const handle = view === 'compose' ? composeHandle : publishHandle;
  handle?.refresh();
  return handle;
}

function mountComposeFocus(): ComposeFocusHandle {
  let signature = '';
  let picker: HTMLSelectElement | null = null;
  let watch: number | null = null;
  let resurfaceHandle: { destroy: () => void } | null = null;
  const cleanups: Array<() => void> = [];

  const syncPersona = (): void => {
    if (!picker) return;
    const current = String(classic().csd.voice_persona ?? '');
    const opts = personaOptions(current);
    const sig = opts.map((o) => o.id).join('|');
    if (picker.dataset.cfSig !== sig) {
      picker.innerHTML = opts.map((o) => `<option value="${escHtml(o.id)}">${escHtml(o.label)}</option>`).join('');
      picker.dataset.cfSig = sig;
    }
    picker.value = current;
    picker.disabled = !classic().cslug;
  };

  const syncMode = (): void => {
    const host = q('#view-compose');
    if (!host) return;
    const { csd, cslug } = classic();
    const mode = composeModeOf(csd.kind);
    host.setAttribute(COMPOSE_MODE_ATTR, mode === 'none' ? '' : mode);
    const sig = `${String(csd.slug ?? cslug)}:${mode}`;
    if (shouldCollapseLowFreq(mode) && sig !== signature) {
      for (const id of LOW_FREQ_DETAILS) {
        const details = q<HTMLDetailsElement>(`#${id}`);
        if (details) details.open = false;
      }
    }
    signature = sig;
    syncPersona();
  };

  const onPersonaChange = (ev: Event): void => {
    const select = ev.target as HTMLSelectElement | null;
    const slug = classic().cslug;
    if (!select || !slug) return;
    const persona = select.value;
    select.disabled = true;
    void postJSON<{ voice_persona?: string }>('/api/compose/novel-summary', {
      confirm: true, slug, action: 'persona', voice_persona: persona,
    }).then((res) => {
      const csd = (window as unknown as { state?: ClassicState }).state?.csd;
      if (csd) csd.voice_persona = String(res.voice_persona ?? persona);
      showToast(persona ? `文风人设已切换：${persona}` : '文风人设已回档案缺省', 'ok');
    }).catch((err: unknown) => showToast(`人设切换失败：${(err as Error).message}`, 'err'))
      .finally(syncPersona);
  };

  const ensurePicker = (): void => {
    const budget = q('#cm-budget');
    if (!budget || q('#col-cf-persona')) return;
    const row = document.createElement('div');
    row.className = 'cf-persona';
    row.id = 'col-cf-persona';
    row.innerHTML = '<label class="cf-persona-l" for="col-cf-persona-sel">文风人设 ' +
      '<span class="muted">VOICE.md</span></label><select class="input" id="col-cf-persona-sel" ' +
      'title="会话级文风人设（空=跟随档案）"></select>';
    budget.before(row);
    picker = row.querySelector('select');
    picker?.addEventListener('change', onPersonaChange);
  };

  // 采纳入稿：等 classic 会话状态翻到 adopted 再给带动作的 Toast（不改 cmAdopt 本体）。
  const armAdoptWatch = (ev: Event): void => {
    if (!(ev.target as HTMLElement | null)?.closest('#cm-adopt-btn')) return;
    if (watch !== null) window.clearInterval(watch);
    const slug = classic().cslug;
    let ticks = 0;
    watch = window.setInterval(() => {
      const csd = classic().csd;
      const done = String(csd.status ?? '') === 'adopted';
      if (!done && ++ticks <= 300) return;
      if (watch !== null) window.clearInterval(watch);
      watch = null;
      if (!done) return;
      const final = String(csd.final_article ?? `${slug}.md`);
      const href = editorialHref(final);
      if (href) toastWithAction(`已入稿：${final}`, '进入同屏审改台 →', () => { window.location.hash = href.slice(1); });
    }, 400);
  };

  for (const sel of ['#cm-sessions', '#cm-novel', '#cm-grid']) observe(sel, syncMode, cleanups);
  document.addEventListener('click', armAdoptWatch);
  cleanups.push(() => document.removeEventListener('click', armAdoptWatch));
  window.addEventListener('hashchange', syncMode);
  cleanups.push(() => window.removeEventListener('hashchange', syncMode));

  // P1-1 写作期主动浮现（#compose）：右栏懒挂，编辑面取当前块 textarea（无 → 文本 null 不发请求）
  const ensureResurface = (): void => {
    if (resurfaceHandle) return;
    const host = q('#cm-grid .cm-col.action-group:last-child') ?? q('#view-compose .cm-col:last-child');
    const blocks = q('#cm-blocks');
    if (!host || !blocks) return;
    void import('./material_resurface').then((mod) => {
      if (resurfaceHandle || !host.isConnected) return;
      const activeTa = (): HTMLTextAreaElement | null =>
        blocks.querySelector('.cm-edit-area') as HTMLTextAreaElement | null;
      resurfaceHandle = mod.mountMaterialResurface(host, {
        getText: () => activeTa()?.value ?? null,
        getCursorOffset: () => activeTa()?.selectionStart ?? 0,
        insertAtCursor: (token) => {
          const ta = activeTa();
          if (!ta) return false;
          const from = ta.selectionStart ?? ta.value.length;
          const to = ta.selectionEnd ?? from;
          ta.value = ta.value.slice(0, from) + token + ta.value.slice(to);
          ta.selectionStart = ta.selectionEnd = from + token.length;
          ta.dispatchEvent(new Event('input', { bubbles: true }));
          return true;
        },
        boundIds: () => {
          const mats = (classic().csd.materials as Array<{ id?: string }> | undefined) ?? [];
          return mats.map((m) => String(m?.id ?? '')).filter(Boolean);
        },
      });
    }).catch(() => undefined);
  };

  return {
    refresh: () => {
      if (!q('#view-compose')) return;
      ensurePicker();
      ensureResurface();
      syncMode();
    },
    destroy: () => {
      if (watch !== null) window.clearInterval(watch);
      watch = null;
      resurfaceHandle?.destroy();
      resurfaceHandle = null;
      for (const fn of cleanups) fn();
      cleanups.length = 0;
      picker?.removeEventListener('change', onPersonaChange);
      picker = null;
      q('#col-cf-persona')?.remove();
      composeHandle = null;
    },
  };
}

export { mountPublishReadiness, pathFromHash, readinessBadgeHtml, readinessOf } from './column_publish_readiness';
