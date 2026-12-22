/**
 * B1-S2 右栏「🎯 本场焦点」按需浮现检查器 + CM6 光标切场纯逻辑。
 *
 * 设计依据：WaveB1 详细设计 §3.5.2 / §四 B1-S2；消费 B1-S1 已落地面
 * `GET /api/book/context` 的 `surfacing` 字段（`core/fiction/surfacing.build_surfacing`）。
 *
 * 硬性点：① 光标切场只在跨 `SceneSpan` 时经 500ms 防抖触发（`createSceneSwitchScheduler`），
 * 同场景/未命中一律不排程——杜绝「光标移动 → 请求风暴」；② 一键设防 POV 的回写由
 * book_desk 走 `applyExternalChange`（不进撤销栈），本模块只出模型。
 *
 * 纯函数正典在本文件（`frontend/tests/book_surfacing.test.ts` 锁行为）；DOM 渲染
 * 不在 vitest（node 环境无 jsdom），由 §八走查清单覆盖。
 */

import { el as elBase } from '../core/dom';
import type { SceneSpanView } from './book_beats';

// 本模块以 `SceneSpanView` 为核心入参，重导出便于调用方与单测统一从本模块取类型。
export type { SceneSpanView } from './book_beats';

/** dom.el 的窄包装（语义同 core/dom.el / book_desk.el / book_panels.el）。 */
function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 服务端视图形状（B1-S1 core/fiction/surfacing.py::build_surfacing） ──────
export interface SurfacingEntityView {
  id: string;
  name: string;
  type: string;
  reason: string;
  identity: string;
  latest_progression: string | null;
  latest_at: string | null;
}

export interface SurfacingHookView {
  id: string;
  title: string;
  derived: string;
  priority: number;
  is_overdue: boolean;
  planted_chapter_display: number | null;
  linked_entities: string[];
}

export interface PovGuardView {
  protected: boolean;
  pov_id: string | null;
  pov_name: string | null;
  source: 'scene' | 'chapter_default' | 'none';
  excluded_count: number;
  excluded_holders: string[];
}

export interface SurfacingPayload {
  active_entities: SurfacingEntityView[];
  total_included: number;
  active_hooks: SurfacingHookView[];
  overdue_total: number;
  pov_guard: PovGuardView;
}

/** 从 `GET /api/book/context` 响应提取 `surfacing`（旧响应无该键时返回 null，纯读无副作用）。 */
export function surfacingFromContext(ctx: unknown): SurfacingPayload | null {
  const s = (ctx as { surfacing?: unknown } | null | undefined)?.surfacing;
  return s && typeof s === 'object' ? (s as SurfacingPayload) : null;
}


/** 给定 1 基光标行号，查找命中的 SceneSpan（双向闭区间）；无命中返回 null。 */
export function findSceneAtLine(scenes: readonly SceneSpanView[], line1: number): SceneSpanView | null {
  if (!Number.isFinite(line1)) return null;
  for (const s of scenes) {
    if (line1 >= s.start_line && line1 <= s.end_line) return s;
  }
  return null;
}


export interface PovShieldModel {
  tone: 'warn' | 'shield' | 'ok';
  icon: string;
  text: string;
  detail: string;
  /** protected=false 时才渲染一键设防下拉 */
  needDropdown: boolean;
}

/** POV 防火墙状态条三态（无守卫/有守卫且隔离了秘密/有守卫且零隔离）。 */
export function povShieldModel(guard: PovGuardView | null): PovShieldModel {
  if (!guard || !guard.protected) {
    return {
      tone: 'warn',
      icon: '⚠',
      text: '本场未设防',
      detail: '未设防时所有角色的秘密都可能进入上下文。选一个视角人物即可隔离他人秘密。',
      needDropdown: true,
    };
  }
  const name = guard.pov_name || guard.pov_id || '(未命名)';
  if (guard.excluded_count > 0) {
    const holders = (guard.excluded_holders || []).filter(Boolean);
    return {
      tone: 'shield',
      icon: '🛡',
      text: `已为 ${name} 隔离 ${guard.excluded_count} 条他人秘密`,
      detail: holders.length ? `持有人：${holders.join('、')}` : '',
      needDropdown: false,
    };
  }
  return { tone: 'ok', icon: '🛡', text: `视角：${name}（防火墙已设防）`, detail: '', needDropdown: false };
}

/** 出场人物卡模型：身份 + 最新状态（`latest_progression @ latest_at`）。 */
export function entityCardModel(e: SurfacingEntityView): { name: string; identity: string; latest: string } {
  const identity = (e.identity || '').trim() || '（尚无身份设定）';
  const prog = (e.latest_progression || '').trim();
  const at = (e.latest_at || '').trim();
  const latest = prog ? (at ? `${prog} · ${at}` : prog) : '';
  return { name: e.name || e.id, identity, latest };
}

/** 伏笔行模型：超期加 ⚠️ 前缀 + 埋章说明。 */
export function hookRowModel(h: SurfacingHookView): { title: string; overdue: boolean; note: string } {
  const planted =
    h.planted_chapter_display !== null && h.planted_chapter_display !== undefined
      ? `埋于第 ${h.planted_chapter_display} 章`
      : '';
  return {
    title: h.title || h.id,
    overdue: !!h.is_overdue,
    note: h.is_overdue ? `超期未回收${planted ? `（${planted}）` : ''}` : planted,
  };
}

/** 下一个空闲伏笔 id（h + 3 位十进制，取现有最大 +1；镜像后端 `next_hook_id`）。 */
export function nextHookId(ids: readonly string[]): string {
  let top = 0;
  for (const id of ids) {
    const m = /^h(\d+)$/.exec(String(id || ''));
    if (m) top = Math.max(top, Number(m[1]) || 0);
  }
  return `h${String(top + 1).padStart(3, '0')}`;
}


export const SCENE_SWITCH_DEBOUNCE_MS = 500;

export interface SceneSwitchScheduler {
  /** 光标行号变化：命中不同场景才启动 500ms 防抖；同场/未命中 → 取消待触发。 */
  onCursorLine(line1: number): void;
  /** 取消未触发的切场（换章/销毁时调用）。 */
  cancel(): void;
  /** 是否存在待触发的切场（测试与调试用）。 */
  pending(): boolean;
}

/** 跨场防抖调度器：把「光标频繁移动」塌缩为「仅在跨场且停顿后回调一次」。 */
export function createSceneSwitchScheduler(opts: {
  getScenes: () => readonly SceneSpanView[];
  getCurrentSid: () => string;
  onSwitch: (sid: string) => void;
  delayMs?: number;
}): SceneSwitchScheduler {
  const delay = opts.delayMs ?? SCENE_SWITCH_DEBOUNCE_MS;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const cancel = (): void => {
    if (timer !== null) clearTimeout(timer);
    timer = null;
  };
  return {
    onCursorLine(line1: number): void {
      const hit = findSceneAtLine(opts.getScenes(), line1);
      cancel();
      if (!hit || hit.sid === opts.getCurrentSid()) return;
      timer = setTimeout(() => {
        timer = null;
        opts.onSwitch(hit.sid);
      }, delay);
    },
    cancel,
    pending: () => timer !== null,
  };
}

export interface SurfacingPanelOpts {
  scene: SceneSpanView | null;
  surfacing: SurfacingPayload | null;
  characters: ReadonlyArray<{ id: string; name: string }>;
  legacyDetailsNode: HTMLElement;
  auditNode?: HTMLElement | null;
  onQuickSetPov: (scene: SceneSpanView, charId: string) => void;
  onOpenHooks: (hookId?: string) => void;
  onQuickAddHook: () => void;
  onOpenCodex: (entityId: string) => void;
  onOpenCodexTab?: () => void;
}

/** 渲染右栏「🎯 本场焦点」：POV 状态条 + 出场人物卡 + 关联/超期伏笔 + 显式审计 + 折叠明细。 */
export function renderSurfacingPanel(body: HTMLElement, opts: SurfacingPanelOpts): void {
  body.innerHTML = '';
  body.setAttribute('aria-label', '本场焦点');
  const surf = opts.surfacing;

  // ① POV 防火墙状态条（两段弹性布局：防止长提示把正文压成 10px 竖条）
  const shield = povShieldModel(surf ? surf.pov_guard : null);
  const bar = el('div', { className: `bk-pov-bar bk-pov-${shield.tone}`, 'data-tone': shield.tone });
  const head = el('div', { className: 'bk-pov-head' });
  head.appendChild(el('span', { className: 'bk-pov-ico', 'aria-hidden': 'true' }, shield.icon));
  const barText = el('div', { className: 'bk-pov-grow' });
  barText.appendChild(el('strong', { className: 'bk-pov-text' }, shield.text));
  if (shield.detail) barText.appendChild(el('span', { className: 'bk-pov-detail' }, shield.detail));
  head.appendChild(barText);
  bar.appendChild(head);
  if (shield.needDropdown) {
    const acts = el('div', { className: 'bk-pov-actions' });
    if (!opts.scene) {
      acts.appendChild(el('span', { className: 'bk-pov-noop' }, '先选中场景'));
    } else if (opts.characters.length === 0) {
      acts.appendChild(el('span', { className: 'bk-pov-noop' }, '暂无可选人物'));
      if (opts.onOpenCodexTab) {
        const go = el('button', { className: 'btn btn-sm', type: 'button' }, '去设定建角色');
        go.addEventListener('click', () => opts.onOpenCodexTab?.());
        acts.appendChild(go);
      }
    } else {
      const pick = el('select', { className: 'input bk-pov-pick', 'aria-label': '选择视角人物' });
      pick.appendChild(el('option', { value: '' }, '选择视角人物…'));
      for (const c of opts.characters) pick.appendChild(el('option', { value: c.id }, c.name));
      const set = el('button', { className: 'btn btn-primary btn-sm', type: 'button' }, '一键设防');
      set.addEventListener('click', () => {
        const id = pick.value;
        if (id && opts.scene) opts.onQuickSetPov(opts.scene, id);
      });
      acts.appendChild(pick);
      acts.appendChild(set);
    }
    bar.appendChild(acts);
  }
  body.appendChild(bar);

  if (!surf) {
    body.appendChild(el('p', { className: 'bk-panel-note' }, '本场焦点读取中（失败可在下方明细里重试预览）。'));
  } else {
    // ② 本场出场人物与设定状态卡
    const cards = el('div', { className: 'bk-surf-entities' });
    cards.appendChild(
      el('h3', {}, `本场在场（${surf.active_entities.length} / 入选 ${surf.total_included}）`),
    );
    if (!surf.active_entities.length) {
      cards.appendChild(el('p', { className: 'bk-panel-note' }, '本场暂无识别到的出场实体。'));
    } else {
      for (const e of surf.active_entities) {
        const m = entityCardModel(e);
        const row = el('div', { className: 'bk-surf-ent' });
        const head = el('div', { className: 'bk-surf-ent-head' });
        const link = el('button', { className: 'bk-surf-ent-name', type: 'button' }, m.name);
        link.title = '打开「设定」页签查看该实体';
        link.addEventListener('click', () => opts.onOpenCodex(e.id));
        head.appendChild(link);
        head.appendChild(el('span', { className: 'bk-surf-ent-type' }, e.type));
        row.appendChild(head);
        row.appendChild(el('p', { className: 'bk-surf-ent-id' }, m.identity));
        if (m.latest) row.appendChild(el('p', { className: 'bk-surf-ent-latest' }, m.latest));
        cards.appendChild(row);
      }
    }
    body.appendChild(cards);

    // ③ 关联未回收 / 超期伏笔提醒（逾期置顶由后端排序，此处照序渲染）
    const hooks = el('div', { className: 'bk-surf-hooks' });
    const hooksHead = el('div', { className: 'bk-surf-hooks-head' });
    hooksHead.appendChild(el('h3', {}, `关联 / 超期伏笔（${surf.active_hooks.length}）`));
    const add = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '+ 新建伏笔');
    add.addEventListener('click', () => opts.onQuickAddHook());
    hooksHead.appendChild(add);
    hooks.appendChild(hooksHead);
    if (surf.overdue_total > 0) {
      hooks.appendChild(el('p', { className: 'bk-panel-note bk-surf-overdue' }, `共 ${surf.overdue_total} 条超期未回收`));
    }
    if (!surf.active_hooks.length) {
      hooks.appendChild(el('p', { className: 'bk-panel-note' }, '本场暂无关联或超期伏笔。'));
    } else {
      for (const h of surf.active_hooks) {
        const m = hookRowModel(h);
        const row = el('div', { className: `bk-surf-hook${m.overdue ? ' is-overdue' : ''}`, 'data-overdue': m.overdue ? '1' : '0' });
        const btn = el('button', { className: 'bk-surf-hook-t', type: 'button' }, `${m.overdue ? '⚠️ ' : ''}${m.title}`);
        btn.title = '跳到「伏笔」页签查看';
        btn.addEventListener('click', () => opts.onOpenHooks(h.id));
        row.appendChild(btn);
        if (m.note) row.appendChild(el('span', { className: 'bk-surf-hook-note' }, m.note));
        hooks.appendChild(row);
      }
    }
    body.appendChild(hooks);
  }

  if (opts.auditNode) body.appendChild(opts.auditNode);

  // ④ 折叠「上下文预算与 9 层装配明细」
  const det = el('details', { className: 'bk-surf-details' });
  det.appendChild(el('summary', {}, '上下文预算与 9 层装配明细'));
  det.appendChild(opts.legacyDetailsNode);
  body.appendChild(det);
}
