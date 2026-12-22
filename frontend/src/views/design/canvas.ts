/**
 * `#design` 画布与面板渲染（SVG 挂载 / 选框手柄 / 图层 / 模板 / 属性 / 背景 / 同步）。
 */
import { escHtml } from '../../core/dom';
import {
  DBLENDS,
  DBG_LABEL,
  DFITS,
  DMASKS,
  DPATS,
  DSLOT_LABEL,
  DTPL_LABEL,
  DTXT,
  SPEC_LABEL,
  ensureLayerProps,
  layerNameOf,
  type DesignState,
} from './types';

export const elById = <T extends HTMLElement = HTMLElement>(id: string): T | null =>
  typeof document === 'undefined' ? null : (document.getElementById(id) as T | null);

function loadFailCard(what: string, err: string, retry: string): string {
  return `<div class="notice-card is-error" role="alert"><div class="n-body"><h3>⚠ 加载失败：${escHtml(what)}</h3><p>${escHtml(err || '服务未响应')}</p><div class="n-act"><button class="btn" type="button" data-loadretry="${escHtml(retry)}">重试</button></div></div></div>`;
}

export function isBgNode(dv: DesignState, n: Element, ord: number): boolean {
  const cls = String(n.getAttribute('class') || '');
  if (cls.includes('dvbg') || cls.includes('dvclip')) return true;
  return ord === 0 && n.tagName === 'rect' && Number(n.getAttribute('width')) === dv.w;
}

export function selNode(dv: DesignState): Element | null {
  if (dv.sel < 0) return null;
  return elById('dv-stage')?.querySelector(`[data-o="${dv.sel}"]`) ?? null;
}

export function textParamOf(
  dv: DesignState,
  n: Element,
): { key: string; full: string; seg: number } | null {
  const t = n.getAttribute('data-t');
  if (t && t in dv.params) return { key: t, full: String(dv.params[t] ?? ''), seg: -1 };
  const txt = (n.textContent || '').trim();
  for (const k of Object.keys(dv.params)) {
    const v = dv.params[k];
    if (typeof v === 'string' && v === txt) return { key: k, full: v, seg: -1 };
  }
  if (dv.params.paragraphs) {
    const segs = String(dv.params.paragraphs).split('\n\n');
    for (let b = 0; b < segs.length; b++) {
      if (segs[b].trim() === txt) return { key: 'paragraphs', full: String(dv.params.paragraphs), seg: b };
    }
  }
  return null;
}

export function imageSlotKeyOf(dv: DesignState, n: Element): string | null {
  const href = n.getAttribute('href') || '';
  const schema = dv.tmeta[dv.tpl]?.params_schema || {};
  let first: string | null = null;
  for (const k of Object.keys(schema)) {
    if (schema[k].type !== 'image_slot') continue;
    if (!first) first = k;
    const v = dv.params[k];
    const src = v && typeof v === 'object' ? (v as { src?: string }).src : v;
    if (src && src === href) return k;
  }
  return first;
}

export function emptyImageSlots(dv: DesignState): string[] {
  const schema = dv.tmeta[dv.tpl]?.params_schema || {};
  const out: string[] = [];
  for (const k of Object.keys(schema)) {
    if (schema[k].type !== 'image_slot') continue;
    const v = dv.params[k];
    const src = v && typeof v === 'object' ? (v as { src?: string }).src : v;
    if (!src) out.push(k);
  }
  return out;
}

export function mountSvgStage(dv: DesignState, setStatus: (st: DesignState['st']) => void): void {
  const stage = elById('dv-stage');
  if (!stage) return;
  stage.innerHTML = dv.svg;
  const svgEl = stage.querySelector('svg');
  if (!svgEl) {
    dv.svg = '';
    setStatus('idle');
    return;
  }
  dv.w = Number(svgEl.getAttribute('width')) || dv.w;
  dv.h = Number(svgEl.getAttribute('height')) || dv.h;
  const kids: Element[] = [];
  for (let i = 0; i < svgEl.children.length; i++) {
    const n = svgEl.children[i];
    if (isBgNode(dv, n, i)) continue;
    kids.push(n);
  }
  if (!dv.order || dv.order.length !== kids.length) {
    dv.order = kids.map((_, j) => j);
  } else {
    dv.order.forEach((oi) => {
      if (kids[oi]) svgEl.appendChild(kids[oi]);
    });
  }
  kids.forEach((n2, j) => {
    n2.setAttribute('data-o', String(j));
    const t = DTXT[dv.tpl]?.[j];
    if (t) n2.setAttribute('data-t', t);
    const p = dv.dpos[j];
    const lp = dv.lprops[j] || {};
    if (p) n2.setAttribute('transform', `translate(${p[0]},${p[1]})`);
    if (lp.opacity != null && lp.opacity !== 1) n2.setAttribute('opacity', String(lp.opacity));
    else n2.removeAttribute('opacity');
    if (lp.blend && lp.blend !== 'normal') n2.setAttribute('style', `mix-blend-mode:${lp.blend}`);
    else n2.removeAttribute('style');
    (n2 as SVGElement).style.display = lp.visible === false ? 'none' : '';
    if (lp.fill && n2.tagName === 'text') n2.setAttribute('fill', lp.fill);
  });
}

export function drawHandles(dv: DesignState): void {
  const stage = elById('dv-stage');
  const svgEl = stage?.querySelector('svg');
  if (!svgEl) return;
  svgEl.querySelector('.dv-hd')?.remove();
  if (dv.sel < 0) return;
  const n = stage?.querySelector(`[data-o="${dv.sel}"]`) as SVGGraphicsElement | null;
  if (!n || typeof n.getBBox !== 'function') return;
  const b = n.getBBox();
  const hh = 9 / (dv.k || 1);
  const h2 = hh / 2;
  const corners = [
    [b.x, b.y],
    [b.x + b.width, b.y],
    [b.x, b.y + b.height],
    [b.x + b.width, b.y + b.height],
  ];
  let g = `<g class="dv-hd"><rect x="${b.x - 4}" y="${b.y - 4}" width="${b.width + 8}" height="${b.height + 8}" vector-effect="non-scaling-stroke"/>`;
  for (const c of corners) {
    g += `<rect class="h" x="${c[0] - h2}" y="${c[1] - h2}" width="${hh}" height="${hh}" vector-effect="non-scaling-stroke"/>`;
  }
  svgEl.insertAdjacentHTML('beforeend', `${g}</g>`);
}

export function paintColorChips(dv: DesignState): void {
  const host = elById('dv-colors');
  if (!host) return;
  if (dv.slotFail) {
    host.innerHTML = loadFailCard('色槽列表', dv.slotFail, 'dvSlotsRetry');
    return;
  }
  const slots = dv.slots.length ? dv.slots : ['primary', 'text', 'muted', 'background', 'accent'];
  const swatch = (s: string) =>
    `<button class="chip${dv.params.background_slot === s ? ' is-active' : ''}" data-dslot="${escHtml(s)}" title="${escHtml(s)}" style="background:${escHtml(dv.slotHexes[s] || 'var(--paper-2)')}"></button>`;
  const rec = dv.recent.filter((s) => slots.includes(s));
  host.innerHTML = (rec.length ? `<span class="dv-cap">最近</span>${rec.map(swatch).join('')}` : '') + slots.map(swatch).join('');
}

export function paintTemplates(dv: DesignState): void {
  const host = elById('dv-tpls');
  if (!host) return;
  if (dv.tplFail) {
    host.innerHTML = loadFailCard('模板注册表', dv.tplFail, 'dvSlotsRetry');
    return;
  }
  if (!dv.tpls.length) {
    host.innerHTML = '<p class="dv-hint">模板加载中…</p>';
    return;
  }
  host.innerHTML = dv.tpls
    .map((m) => `<button class="dv-tpl${dv.tpl === m.id ? ' is-active' : ''}" data-dtpl="${escHtml(m.id)}"><b>${escHtml(DTPL_LABEL[m.id] || m.id)}</b><span>${escHtml(m.kind)}</span></button>`)
    .join('');
}

export function paintSpecs(dv: DesignState): void {
  const host = elById('dv-specs');
  if (!host) return;
  const specs = dv.tmeta[dv.tpl]?.specs || dv.specs;
  dv.specs = specs.slice();
  host.innerHTML = specs
    .map((sp) => `<button class="chip${dv.spec === sp ? ' is-active' : ''}" data-dspec="${escHtml(sp)}">${escHtml(SPEC_LABEL[sp] || sp)}</button>`)
    .join('');
}

export function paintLayers(dv: DesignState): void {
  const host = elById('dv-layers');
  if (!host) return;
  if (!dv.svg) {
    host.innerHTML = '<p class="dv-hint">先载入设计稿</p>';
    return;
  }
  const order = dv.order || [];
  const stage = elById('dv-stage');
  const rows: string[] = [];
  for (let j = order.length - 1; j >= 0; j--) {
    const i = order[j];
    const lp = dv.lprops[i] || {};
    const n = stage?.querySelector(`[data-o="${i}"]`) ?? null;
    rows.push(
      `<div class="dv-lrow${dv.sel === i ? ' is-active' : ''}${lp.locked ? ' is-locked' : ''}${lp.visible === false ? ' eyehidden' : ''}" data-lrow="${i}" draggable="true">`
      + `<span class="dv-lname">${escHtml(layerNameOf(i, n))}</span><span class="dv-lz">z${j}</span>`
      + `<button class="dv-leye${lp.visible === false ? ' is-off' : ''}" data-dleye="${i}" title="${lp.visible === false ? '显示' : '隐藏'}">${lp.visible === false ? '⭘' : '👁'}</button>`
      + `<button class="dv-lok${lp.locked ? ' is-on' : ''}" data-dlok="${i}" title="${lp.locked ? '解锁' : '锁定'}">${lp.locked ? '🔒' : '⭘'}</button></div>`,
    );
  }
  host.innerHTML = rows.join('') || '<p class="dv-hint">无元素</p>';
}

export function paintProps(dv: DesignState): void {
  const host = elById('dv-prop-el');
  if (!host) return;
  const n = selNode(dv);
  const empty = emptyImageSlots(dv);
  if (!n && !empty.length) {
    host.hidden = true;
    host.innerHTML = '';
    return;
  }
  if (!n) {
    host.innerHTML = `<p class="dv-prop-title">空图片槽</p>${empty.map((k) => `<div class="dv-prop-row"><label>${escHtml(DSLOT_LABEL[k] || k)}</label><button class="btn" data-dvpick="slot" data-dvslot="${escHtml(k)}">从素材库选图</button><button class="btn" data-dvgen="slot" data-dvslot="${escHtml(k)}">✨ AI 生图</button></div>`).join('')}<p class="dv-hint">选图后点画布图片元素可调 fit/蒙版</p>`;
    host.hidden = false;
    return;
  }
  const i = dv.sel;
  const lp = ensureLayerProps(dv, i);
  let html = `<p class="dv-prop-title">元素属性 · ${escHtml(layerNameOf(i, n))}</p>`;
  if (n.tagName === 'text') {
    const tp = textParamOf(dv, n);
    html += `<div class="dv-prop-row"><label>内容</label><input class="input" id="dv-prop-text" data-dvkey="${escHtml(tp ? tp.key : '')}" value="${escHtml(tp ? tp.full : '')}"${tp ? '' : ' disabled'}></div>`;
    if (tp?.key === 'paragraphs') html += '<p class="dv-hint">多段正文（空行分段）——编辑的是整个 paragraphs 槽</p>';
    html += `<div class="dv-prop-row"><label>颜色</label><input type="color" id="dv-prop-fill" value="${escHtml(lp.fill || '#1f2937')}"></div><p class="dv-hint">字号/对齐用下方「排版」chips</p>`;
  } else if (n.tagName === 'image') {
    const key = imageSlotKeyOf(dv, n);
    if (key) {
      const v = dv.params[key];
      const cur = (v && typeof v === 'object' ? v : { src: '', fit: 'cover', mask: 'none' }) as { fit?: string; mask?: string };
      const mid = dv.matIds[`slot:${key}`] || '';
      html += `<div class="dv-prop-row"><label>图片</label><button class="btn" data-dvpick="slot" data-dvslot="${escHtml(key)}">从素材库选图</button><button class="btn" data-dvgen="slot" data-dvslot="${escHtml(key)}">✨ AI 生图</button>${mid ? `<button class="btn" data-dvgen="slot" data-dvslot="${escHtml(key)}" data-dvbase="${escHtml(mid)}">✨ AI 改图</button>` : ''}</div>`;
      html += `<div class="dv-prop-row"><label>填充</label><div class="chips">${DFITS.map((f) => `<button class="chip${cur.fit === f ? ' is-active' : ''}" data-dvfit="${escHtml(key)}" data-fv="${f}">${f === 'cover' ? '铺满' : '完整'}</button>`).join('')}</div></div>`;
      html += `<div class="dv-prop-row"><label>蒙版</label><div class="chips">${DMASKS.map((mk) => `<button class="chip${cur.mask === mk ? ' is-active' : ''}" data-dvmask="${escHtml(key)}" data-fv="${mk}">${({ none: '无', rounded: '圆角', circle: '圆形', arch: '拱形' }[mk])}</button>`).join('')}</div></div>`;
    } else {
      html += '<p class="dv-hint">该图片元素不属模板槽位（仅可调层级/透明度）</p>';
    }
  }
  if (empty.length && n.tagName !== 'image') {
    html += `<p class="dv-prop-title">空图片槽</p>${empty.map((k) => `<div class="dv-prop-row"><label>${escHtml(DSLOT_LABEL[k] || k)}</label><button class="btn" data-dvpick="slot" data-dvslot="${escHtml(k)}">选图</button><button class="btn" data-dvgen="slot" data-dvslot="${escHtml(k)}">✨ AI 生图</button></div>`).join('')}`;
  }
  html += `<div class="dv-prop-row"><label>透明</label><input type="range" min="0" max="1" step="0.05" value="${lp.opacity != null ? lp.opacity : 1}" id="dv-prop-op" style="flex:1"></div>`;
  html += `<div class="dv-prop-row"><label>混合</label><div class="chips">${DBLENDS.map((bl) => `<button class="chip${(lp.blend || 'normal') === bl ? ' is-active' : ''}" data-dvblend="${bl}">${bl}</button>`).join('')}</div></div>`;
  host.innerHTML = html;
  host.hidden = false;
}

export function paintBgParams(dv: DesignState): void {
  const host = elById('dv-bg-params');
  const bg = dv.bg;
  document.querySelectorAll('#dv-bgt .chip').forEach((c) => {
    c.classList.toggle('is-active', Boolean(bg && c.getAttribute('data-dbgt') === bg.kind));
  });
  if (!host) return;
  if (!bg) {
    host.innerHTML = '<p class="dv-hint">默认=模板背景色槽（v1 语义）</p>';
    return;
  }
  if (bg.kind === 'solid') {
    host.innerHTML = `<div class="dv-prop-row"><label>颜色</label><input type="color" data-dvbg="color" value="${escHtml(bg.color || '#ffffff')}"></div>`;
  } else if (bg.kind === 'linear' || bg.kind === 'radial') {
    const st = bg.stops && bg.stops.length === 2 ? bg.stops : ([[0, '#ffffff'], [1, '#dbeafe']] as [number, string][]);
    host.innerHTML = `<div class="dv-prop-row"><label>起色</label><input type="color" data-dvbg="s0" value="${escHtml(st[0][1])}"></div>`
      + `<div class="dv-prop-row"><label>止色</label><input type="color" data-dvbg="s1" value="${escHtml(st[1][1])}"></div>`
      + (bg.kind === 'linear' ? `<div class="dv-prop-row"><label>角度</label><input class="input" type="number" min="0" max="360" data-dvbg="angle" value="${Number(bg.angle) || 135}"></div>` : '');
  } else if (bg.kind === 'pattern') {
    const patLabel: Record<string, string> = { dots: '·点', grid: '▦格', waves: '〜波', paper: '▤纸' };
    host.innerHTML = `<div class="dv-prop-row"><label>底色</label><input type="color" data-dvbg="color" value="${escHtml(bg.color || '#ffffff')}"></div>`
      + `<div class="dv-prop-row"><label>纹样</label><div class="chips dv-pat">${DPATS.map((pt) => `<button class="chip${(bg.pattern || 'dots') === pt ? ' is-active' : ''}" data-dvpat="${pt}" title="${pt}">${patLabel[pt]}</button>`).join('')}</div></div>`;
  } else {
    const bgMid = dv.matIds.bg || '';
    host.innerHTML = `<div class="dv-prop-row"><label>图片</label><button class="btn" data-dvpick="bg">从素材库选图</button><button class="btn" data-dvgen="bg">✨ AI 生图</button>${bgMid ? `<button class="btn" data-dvgen="bg" data-dvbase="${escHtml(bgMid)}">✨ AI 改图</button>` : ''}</div>`
      + `<div class="dv-prop-row"><label>蒙纱</label><input type="range" min="0" max="1" step="0.05" value="${Number(bg.overlay_alpha) || 0}" data-dvbg="overlay_alpha" style="flex:1"><span class="dv-lz">${Math.round(Number(bg.overlay_alpha) || 0)}</span></div>`
      + `<div class="dv-prop-row"><label>纱色</label><input type="color" data-dvbg="color" value="${escHtml(bg.color || '#000000')}"></div>`;
  }
}

export function syncDesignUI(dv: DesignState): void {
  const pairs: Array<[string, string]> = [
    ['dspec', dv.spec || ''],
    ['dfs', String(dv.params.font_size ?? 'M')],
    ['dal', String(dv.params.align ?? 'left')],
    ['dslot', String(dv.params.background_slot ?? 'background')],
  ];
  for (const [attr, cur] of pairs) {
    document.querySelectorAll(`[data-${attr}]`).forEach((c) => {
      c.classList.toggle('is-active', c.getAttribute(`data-${attr}`) === cur);
    });
  }
  const dirty = elById('dv-dirty');
  if (dirty) dirty.hidden = !dv.dirty;
  const saveBtn = elById<HTMLButtonElement>('dv-save-btn');
  if (saveBtn) saveBtn.disabled = !dv.dirty || dv.st !== 'ready';
  const expBtn = elById<HTMLButtonElement>('dv-export-btn');
  if (expBtn) expBtn.disabled = dv.st !== 'ready';
  const undo = elById('dv-undo');
  if (undo) {
    undo.hidden = !dv.undo.length;
    if (dv.undo.length) undo.textContent = `撤销 ${dv.undo.length} 步 · ⌘Z/⇧⌘Z`;
  }
  const skel = elById('dv-skel');
  if (skel) skel.hidden = dv.st !== 'loading';
  const stage = elById('dv-stage');
  if (stage) stage.hidden = !dv.svg;
  const empty = elById('dv-empty');
  if (empty) empty.hidden = Boolean(dv.svg) || dv.st === 'loading';
  paintLayers(dv);
  paintTemplates(dv);
  paintSpecs(dv);
  paintBgParams(dv);
  paintProps(dv);
}

export { DBG_LABEL };
