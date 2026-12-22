/**
 * #book 写作台共享类型与路由/纯函数子模块（从 book_desk.ts 拆出，ENG-02）。
 *
 * 所有公开符号由 `book_desk.ts` 原样 re-export，外部调用方与 Vitest 测试零改动。
 */

import { el as elBase } from '../core/dom';
import { parseFenceLine, serializeFenceLine, type CandidateView } from './book_beats';

/** dom.el 的窄包装：children 直接收 string（块内调用面更短）；语义同 core/dom.el。 */
export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

export type BookTab = 'scene' | 'codex' | 'hooks' | 'props' | 'derive';

export interface BookRoute {
  slug: string;
  node?: string;
  scene?: string;
  tab?: BookTab;
}

export const BOOK_TABS: readonly BookTab[] = ['scene', 'codex', 'hooks', 'props', 'derive'];

/** hash 参数（shell 已剥掉 `#book?` 前缀）→ 结构化路由；非法 tab 回落 scene。 */
export function parseBookRoute(params: URLSearchParams): BookRoute | null {
  const slug = (params.get('slug') || '').trim();
  if (!slug) return null;
  const rawTab = params.get('tab') || '';
  const tab = (BOOK_TABS as readonly string[]).includes(rawTab) ? (rawTab as BookTab) : 'scene';
  return {
    slug,
    node: params.get('node') || undefined,
    scene: params.get('scene') || undefined,
    tab,
  };
}

/** 结构化路由 → hash 参数串（不含 `#book?`）；缺省项不写进参数，刷新可复原。 */
export function serializeBookRoute(route: BookRoute): string {
  const p = new URLSearchParams();
  p.set('slug', route.slug);
  if (route.node) p.set('node', route.node);
  if (route.scene) p.set('scene', route.scene);
  if (route.tab && route.tab !== 'scene') p.set('tab', route.tab);
  return p.toString();
}

/** 离开当前写作上下文是否需要 flushSave：切出 #book 或换书都算；同书内换章由块内处理。 */
export function needsBookFlush(
  prev: { view: string; slug?: string } | null,
  next: { view: string; slug?: string } | null,
): boolean {
  if (!prev || prev.view !== 'book') return false;
  if (!next || next.view !== 'book') return true;
  return prev.slug !== next.slug;
}

export interface BookTreeNode {
  id: string;
  kind: 'volume' | 'chapter';
  title: string;
  status: string;
  chars?: number;
  target_chars?: number;
  children?: BookTreeNode[];
}

export interface BookPreflightIssue {
  level: 'ok' | 'warn' | 'error';
  code?: string;
  msg?: string;
}

export interface BookViewPayload {
  book?: {
    slug?: string;
    title?: string;
    kind?: string;
    compile_profiles?: Record<string, string>;
    targets?: { total_chars?: number };
  };
  tree?: BookTreeNode[];
  stats?: { chars?: number; total_chars?: number; nodes?: Record<string, { chars?: number }> };
  preflight?: { compile?: BookPreflightIssue[] };
}

export interface ScenePayloadRow {
  sid: string;
  start_line: number;
  end_line: number;
  attrs: Record<string, string>;
}

export interface NodeViewPayload {
  node?: { id?: string; title?: string; status?: string; parent?: string };
  node_id?: string;
  meta?: { id?: string; title?: string; status?: string; target_chars?: number };
  text?: string;
  sha256?: string;
  chars?: number;
  target_chars?: number;
  scenes?: Array<ScenePayloadRow | Record<string, string>>;
  beats?: Record<string, { start_line: number; end_line: number }>;
  candidates?: CandidateView[];
  issues?: Array<{ code?: string; node_id?: string; message?: string; severity?: string }>;
}

export interface BookDeskOptions {
  route: BookRoute;
  hosts: {
    head: HTMLElement;
    tree: HTMLElement;
    editor: HTMLElement;
    panel: HTMLElement;
    msg: HTMLElement;
    dialog: HTMLElement;
  };
  onRoute: (patch: Partial<BookRoute>) => void;
  msg: (
    text: string,
    kind?: 'info' | 'ok' | 'err',
    action?: { label: string; run: () => void },
  ) => void;
}

export interface BookDeskHandle {
  open(patch: Partial<BookRoute>): Promise<void>;
  refresh(scope: 'tree' | 'node' | 'panel' | 'derive'): Promise<void>;
  isDirty(): boolean;
  flushSave(): Promise<boolean>;
  destroy(): void;
}

export interface UndoEntry {
  doneLabel: string;
  inverse: () => Promise<unknown>;
}

export type TreeAct = 'up' | 'down' | 'new-after' | 'snapshot';

const STATUS_LABELS: Record<string, string> = {
  outline: '大纲',
  drafting: '写作中',
  revising: '修改中',
  locked: '已定稿',
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] || status;
}

export function fmtInt(n: number): string {
  return Number(n || 0).toLocaleString('zh-CN');
}

/**
 * B1-S2 一键设防的纯变换：把 `lineText` 围栏行的属性保留、置 `pov=<charId>` 后重新
 * 序列化（映 `scene.sid`）。保留其余属性/顺序、覆盖既有 `pov`。
 */
export function fenceLineWithPov(sid: string, lineText: string, charId: string): string {
  const attrs = { ...parseFenceLine(lineText).attrs, pov: charId };
  return serializeFenceLine(sid, attrs);
}
