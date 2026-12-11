/**
 * B1-S3 拆书配方一键灌注（Wave B-1 §3.5.3「新增模块 2」/ §四 B1-S3）。
 *
 * 装载纪律：本模块**只能**由 `import('./book_template_picker')` 按点击懒加载（§二
 * 风险 5：book_desk chunk gz 余量有限）；book_beats / book_desk 只拿已渲染的折线节点。
 * 数据面（B1-S1 已落地）：`GET /api/deconstruct` 取 templates、`GET /api/deconstruct?template=<n>` 取单模板 sheet + tension_curve。
 * 灌注落盘不在此模块：`onApply` 交 book_desk 走 POST /api/book/beats/save。
 *
 * 纯函数正典（`frontend/tests/book_template_picker.test.ts` 锁行为）；弹层 DOM 行为
 * 由 §八 走查清单覆盖（vitest 为 node 环境、无 jsdom）。
 */
import { getJSON } from '../core/api';
import { el as elBase } from '../core/dom';
import type { BeatSheetView, BeatView } from './book_beats';

/** dom.el 的窄包装：children 直接收 string（语义同 core/dom.el / book_desk.el）。 */
function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 张力折线（纯 SVG，零第三方图表库） ──────────────────────────────
export const SPARK_WIDTH = 240;
export const SPARK_HEIGHT = 36;

/** 纯函数：张力数组（0..1）→ polyline `points`。纵向按本序列 min/max 归一
 *  （单点 / 全等值取居中），任何尺度都画得出来。 */
export function sparklinePoints(
  values: readonly number[],
  width = SPARK_WIDTH,
  height = SPARK_HEIGHT,
  pad = 3,
): string {
  const nums = values.filter((v) => Number.isFinite(v));
  if (!nums.length) return '';
  const innerW = Math.max(1, width - pad * 2);
  const innerH = Math.max(1, height - pad * 2);
  const step = nums.length > 1 ? innerW / (nums.length - 1) : 0;
  const x0 = nums.length > 1 ? pad : pad + innerW / 2;
  const lo = Math.min(...nums);
  const span = Math.max(...nums) - lo;
  const r2 = (n: number): number => Math.round(n * 100) / 100;
  return nums.map((v, i) => `${r2(x0 + step * i)},${r2(pad + innerH - ((span > 0 ? (v - lo) / span : 0.5) * innerH))}`).join(' ');
}

/** 纯函数：SVG 标记串。用 innerHTML 落地而非 `createElementNS`——后者必须带
 *  `http://www.w3.org/2000/svg` 字面量，会被 `test_dist_zero_external_refs` 判成外链
 *  （HTML 解析器遇 `<svg>` 自会切进 SVG 命名空间，无需该字面量）。 */
export function sparklineMarkup(values: readonly number[], width = SPARK_WIDTH, height = SPARK_HEIGHT): string {
  const pts = sparklinePoints(values, width, height);
  if (!pts) return '';
  return (
    `<svg class="bk-spark" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"`
    + ' role="img" aria-label="拆书配方参考张力折线">'
    + `<polyline fill="none" stroke="currentColor" stroke-width="1.5" points="${pts}"></polyline></svg>`
  );
}

/** 内联 SVG 折线节点（宽 240 × 高 36）；空序列 / 无 DOM → null（调用方不渲染）。 */
export function renderTensionSparkline(
  values: readonly number[],
  width = SPARK_WIDTH,
  height = SPARK_HEIGHT,
): SVGSVGElement | null {
  const markup = sparklineMarkup(values, width, height);
  if (!markup || typeof document === 'undefined') return null;
  const wrap = document.createElement('div');
  wrap.innerHTML = markup;
  return (wrap.children[0] as unknown as SVGSVGElement) || null;
}

// ── 服务端视图形状与容错归一 ────────────────────────────────────────
export interface DeconstructTemplateSummary {
  name: string; brief: string; beats: number; source?: { kind?: string; label?: string };
}

export interface TemplatePreview {
  name: string; brief: string; sheet: BeatSheetView; tensionCurve: number[]; beatCount: number;
  /** 引用外部伏笔 id 的拍数（灌注到别的书会被后端以「未知伏笔引用」400 拒）。 */
  hookRefCount: number;
}

const strOf = (v: unknown): string => (typeof v === 'string' ? v.trim() : '');
const strList = (v: unknown): string[] => (Array.isArray(v) ? v.map(strOf).filter((x) => !!x) : []);
const asObj = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;

/** 容错：`GET /api/deconstruct` 的 templates 列表（坏行跳过、不塌）。 */
export function templateRows(payload: unknown): DeconstructTemplateSummary[] {
  const raw = (payload as { templates?: unknown } | null)?.templates;
  if (!Array.isArray(raw)) return [];
  const out: DeconstructTemplateSummary[] = [];
  for (const row of raw) {
    const r = asObj(row);
    const name = r ? strOf(r.name) : '';
    if (!r || !name) continue;
    const src = asObj(r.source) || {};
    out.push({
      name, brief: strOf(r.brief), beats: Number(r.beats) || 0,
      source: { kind: strOf(src.kind) || undefined, label: strOf(src.label) || undefined },
    });
  }
  return out;
}

/** 模板拍的原始行 → 前端 BeatView（补齐 binding / must_* 等只读字段缺省值）。 */
export function beatViewFromRow(row: Record<string, unknown>): BeatView {
  return {
    id: strOf(row.id), title: strOf(row.title), purpose: strOf(row.purpose) || 'setup',
    summary: strOf(row.summary), target_chars: Number(row.target_chars) || 0,
    must_include: strList(row.must_include), must_not_include: strList(row.must_not_include),
    delta: strOf(row.delta), handoff_to_next: strOf(row.handoff_to_next),
    hook_refs: strList(row.hook_refs), status: strOf(row.status) || 'todo',
    binding: 'unbound', // 模板拍尚未在正文里放锚
  };
}

/** 容错：`GET /api/deconstruct?template=` 详情 → 预览模型（坏载荷 → null）。 */
export function previewFromPayload(payload: unknown): TemplatePreview | null {
  const p = asObj(payload);
  const raw = p ? asObj(p.sheet) : null;
  if (!p || !raw) return null;
  const beats = (Array.isArray(raw.beats) ? raw.beats : [])
    .map(asObj)
    .filter((r): r is Record<string, unknown> => !!r)
    .map(beatViewFromRow)
    .filter((b) => !!b.id);
  const brief = strOf(raw.brief);
  const tensionCurve = (Array.isArray(p.tension_curve) ? p.tension_curve : [])
    .filter((v) => v !== null && v !== undefined && v !== '')
    .map((v) => Number(v))
    .filter((v) => Number.isFinite(v));
  return {
    name: strOf(p.name),
    brief,
    sheet: { brief, beats },
    tensionCurve,
    beatCount: beats.length,
    hookRefCount: beats.filter((b) => b.hook_refs.length > 0).length,
  };
}

// ── 弹层（挂到 hosts.dialog；焦点默认落安全项） ──────────────────────
export interface TemplatePickerOpts {
  dialogHost: HTMLElement; hasExistingBeats: boolean;
  onApply: (sheet: BeatSheetView, tensionCurve: number[]) => Promise<void>;
  onMsg: (text: string, kind?: 'info' | 'ok' | 'err') => void;
}

export async function openTemplatePickerDialog(opts: TemplatePickerOpts): Promise<void> {
  const prevFocus = (typeof document !== 'undefined' ? document.activeElement : null) as HTMLElement | null;
  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: 'bk-dlg bk-dlg-wide', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'bk-tpl-title',
  });
  dlg.appendChild(el('h2', { id: 'bk-tpl-title' }, '套用拆书配方'));
  backdrop.appendChild(dlg);
  opts.dialogHost.innerHTML = '';
  opts.dialogHost.appendChild(backdrop);
  const close = (): void => {
    backdrop.remove();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  backdrop.addEventListener('keydown', (ev) => {
    if ((ev as KeyboardEvent).key === 'Escape') {
      ev.preventDefault();
      close();
    }
  });

  const listCol = el('div', { className: 'bk-tpl-list', role: 'listbox', 'aria-label': '拆书配方' });
  const previewCol = el('div', { className: 'bk-tpl-preview' });
  dlg.appendChild(el('div', { className: 'bk-tpl-body' }, [listCol, previewCol]));
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  const apply = el('button', { className: 'btn btn-primary', type: 'button' }, '灌入本章节拍表');
  apply.disabled = true;
  cancel.addEventListener('click', () => close());
  dlg.appendChild(el('div', { className: 'bk-dlg-foot' }, [cancel, apply]));
  cancel.focus(); // 默认焦点 = 安全项（04 §4.5 共同规则）

  let picked: TemplatePreview | null = null;
  apply.addEventListener('click', () => {
    if (!picked) return;
    apply.disabled = true;
    apply.textContent = '灌注中…';
    void opts
      .onApply(picked.sheet, picked.tensionCurve)
      .then(() => close())
      .catch((err: unknown) => {
        apply.disabled = false;
        apply.textContent = '灌入本章节拍表';
        opts.onMsg(`灌注失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      });
  });

  const warn = (text: string): HTMLElement => el('p', { className: 'bk-tpl-warn' }, text);
  const pick = (p: TemplatePreview | null): void => {
    if (!p) {
      opts.onMsg('配方载荷不可用（缺少节拍表）', 'err');
      return;
    }
    picked = p;
    previewCol.innerHTML = '';
    previewCol.appendChild(el('h3', {}, `${p.name} · ${p.beatCount} 拍`));
    if (p.brief) previewCol.appendChild(el('p', { className: 'bk-tpl-brief' }, p.brief));
    const spark = renderTensionSparkline(p.tensionCurve);
    if (spark) {
      const wrap = el('div', { className: 'bk-tpl-spark' }, [el('span', { className: 'bk-tpl-cap' }, '参考张力曲线')]);
      wrap.appendChild(spark as unknown as Node);
      previewCol.appendChild(wrap);
    }
    const list = el('ol', { className: 'bk-tpl-beats' });
    for (const b of p.sheet.beats) list.appendChild(el('li', {}, `${b.id} ${b.title} · 目标 ${b.target_chars} 字`));
    previewCol.appendChild(list);
    if (p.hookRefCount > 0) {
      previewCol.appendChild(
        warn(`其中 ${p.hookRefCount} 拍引用了原书的伏笔 id；灌注到本书时后端会以「未知伏笔引用」拒绝，先删掉这些 hook_refs 或先在本书登记同名伏笔。`),
      );
    }
    if (opts.hasExistingBeats) previewCol.appendChild(warn('本章已有节拍表：灌注将整体覆盖节拍表（正文一行不动）。'));
    apply.disabled = false;
  };

  let templates: DeconstructTemplateSummary[] = [];
  try {
    templates = templateRows(await getJSON('/api/deconstruct'));
  } catch (err) {
    previewCol.innerHTML = '';
    previewCol.appendChild(el('p', { className: 'bk-tpl-note' }, `配方列表读取失败：${err instanceof Error ? err.message : '未知错误'}`));
    return;
  }
  if (!templates.length) {
    listCol.appendChild(el('p', { className: 'bk-tpl-empty' }, '尚无拆书配方'));
    previewCol.innerHTML = '';
    previewCol.appendChild(
      el('p', { className: 'bk-tpl-note' }, '还没有可用的拆书配方。可以先去「拆书实验室」把一本参考小说的章节拆成节拍、存成模板再回来套用；也可以手写节拍。'),
    );
    return;
  }
  const buttons: HTMLElement[] = [];
  for (const t of templates) {
    const b = el('button', { className: 'bk-tpl-item', type: 'button', role: 'option', 'data-name': t.name });
    b.setAttribute('aria-selected', 'false');
    b.appendChild(el('strong', {}, t.name));
    b.appendChild(el('span', { className: 'bk-tpl-meta' }, `${t.beats} 拍${t.source?.label ? ` · ${t.source.label}` : ''}`));
    b.addEventListener('click', () => {
      for (const other of buttons) other.setAttribute('aria-selected', other === b ? 'true' : 'false');
      void getJSON(`/api/deconstruct?template=${encodeURIComponent(t.name)}`)
        .then((payload) => pick(previewFromPayload(payload)))
        .catch((err: unknown) => opts.onMsg(`配方预览失败：${err instanceof Error ? err.message : '未知错误'}`, 'err'));
    });
    buttons.push(b);
    listCol.appendChild(b);
  }
}
