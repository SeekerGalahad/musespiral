/**
 * `#design` 单图编辑器状态模型与纯函数（ENG-03 Slice 2，自 ui_src/views/design.js 迁出）。
 */

export interface BgConfig {
  kind: 'solid' | 'linear' | 'radial' | 'pattern' | 'image' | string;
  color?: string;
  angle?: number;
  pattern?: string;
  image?: string;
  overlay_alpha?: number;
  stops?: [number, string][];
}

export interface LayerProps {
  opacity: number;
  locked: boolean;
  visible: boolean;
  blend: string;
  fill: string;
}

export interface TemplateMeta {
  id: string;
  kind: string;
  specs?: string[];
  backgrounds?: string[];
  color_slots?: string[];
  params_schema?: Record<string, { type?: string }>;
}

export interface DesignSnapshot {
  p: Record<string, unknown>;
  s: string;
  dp: string;
  o: number[] | null;
  spec: string;
  bg: BgConfig | null;
  lp: Record<number, LayerProps>;
  mi: Record<string, string>;
}

export interface DesignDrag {
  n: Element;
  i: number;
  sx: number;
  sy: number;
  moved: boolean;
  pre: DesignSnapshot;
  gx?: number;
  gy?: number;
}

export interface DesignPickTarget {
  mode: string;
  slot: string;
  art?: string;
  tpl?: string;
  loadGen?: number;
}

export interface DesignState {
  art: string;
  kind: string;
  tpl: string;
  spec: string;
  specs: string[];
  params: Record<string, unknown>;
  svg: string;
  w: number;
  h: number;
  k: number;
  st: 'idle' | 'loading' | 'ready' | 'saving' | 'exporting';
  dirty: boolean;
  sel: number;
  dpos: Record<number, [number, number]>;
  order: number[] | null;
  undo: DesignSnapshot[];
  redo: DesignSnapshot[];
  q: number;
  timer: ReturnType<typeof setTimeout> | null;
  loadGen: number;
  drag: DesignDrag | null;
  dragRow: number | null;
  pendSpec: string;
  slots: string[];
  slotHexes: Record<string, string>;
  recent: string[];
  loadedOnce: boolean;
  slotFail: string;
  tplFail: string;
  tpls: TemplateMeta[];
  tmeta: Record<string, TemplateMeta>;
  bg: BgConfig | null;
  lprops: Record<number, LayerProps>;
  pick: DesignPickTarget | null;
  matIds: Record<string, string>;
}

export const DEFAULT_SPECS = [
  'xhs-3x4', 'xhs-4x5', 'square', 'mp', 'wide16x9', 'bili16x10', 'vertical9x16',
];

export const DSIZE: Record<string, [number, number]> = {
  'xhs-3x4': [1242, 1656],
  'xhs-4x5': [1242, 1553],
  square: [1080, 1080],
  mp: [900, 383],
  wide16x9: [1242, 700],
  bili16x10: [1600, 1000],
  vertical9x16: [1080, 1920],
  'article-long': [1080, 8000],
};

export const DTXT: Record<string, Record<number, string>> = {
  'xhs-card': { 1: 'tag', 2: 'title', 3: 'hook' },
};

export const DBG_LABEL: Record<string, string> = {
  solid: '纯色',
  linear: '线性渐变',
  radial: '径向渐变',
  pattern: '纹样',
  image: '图片',
};

export const DPATS = ['dots', 'grid', 'waves', 'paper'];
export const DFITS = ['cover', 'contain'];
export const DMASKS = ['none', 'rounded', 'circle', 'arch'];
export const DBLENDS = ['normal', 'multiply', 'screen', 'overlay'];

export const DTPL_LABEL: Record<string, string> = {
  'vermilion-slab': '朱砂厚板',
  'indigo-slab': '靛蓝厚板',
  'xhs-card': '社媒卡',
  'points-three': '三要点',
  'article-long': '图文长页',
  'xhs-cover-pro': '小红书封面',
  'interview-card': '访谈卡',
  'list-three': '三点卡',
  'quote-poster': '金句海报',
  'chapter-divider': '章节分隔',
};

export const DSLOT_LABEL: Record<string, string> = {
  hero_image: '头图',
  avatar: '头像',
};

export const SPEC_LABEL: Record<string, string> = {
  'xhs-3x4': '3:4',
  'xhs-4x5': '4:5',
  square: '1:1',
  mp: '2.35:1',
  wide16x9: '16:9',
  bili16x10: '16:10',
  vertical9x16: '9:16',
  'article-long': '长图',
};

export function createInitialDesignState(): DesignState {
  return {
    art: '',
    kind: 'social',
    tpl: 'xhs-card',
    spec: 'xhs-3x4',
    specs: DEFAULT_SPECS.slice(),
    params: {},
    svg: '',
    w: 0,
    h: 0,
    k: 1,
    st: 'idle',
    dirty: false,
    sel: -1,
    dpos: {},
    order: null,
    undo: [],
    redo: [],
    q: 0,
    timer: null,
    loadGen: 0,
    drag: null,
    dragRow: null,
    pendSpec: '',
    slots: [],
    slotHexes: {},
    recent: [],
    loadedOnce: false,
    slotFail: '',
    tplFail: '',
    tpls: [],
    tmeta: {},
    bg: null,
    lprops: {},
    pick: null,
    matIds: {},
  };
}

export function specToMgSize(spec: string): string {
  if (spec === 'xhs-3x4' || spec === 'xhs-4x5') return '768x1024';
  if (spec === 'mp' || spec === 'wide16x9' || spec === 'bili16x10') return '1536x864';
  if (spec === 'vertical9x16') return '864x1536';
  return '1024x1024';
}

export function snapDesign(dv: DesignState): DesignSnapshot {
  return {
    p: { ...dv.params },
    s: dv.svg,
    dp: JSON.stringify(dv.dpos),
    o: dv.order ? dv.order.slice() : null,
    spec: dv.spec,
    bg: dv.bg ? (JSON.parse(JSON.stringify(dv.bg)) as BgConfig) : null,
    lp: JSON.parse(JSON.stringify(dv.lprops)) as Record<number, LayerProps>,
    mi: { ...dv.matIds },
  };
}

export function ensureLayerProps(dv: DesignState, i: number): LayerProps {
  let lp = dv.lprops[i];
  if (!lp) {
    lp = { opacity: 1, locked: false, visible: true, blend: 'normal', fill: '' };
    dv.lprops[i] = lp;
  }
  return lp;
}

export function buildBgOut(dv: DesignState): BgConfig | null {
  if (!dv.bg || !dv.bg.kind) return null;
  if (dv.bg.kind === 'image' && !dv.bg.image) return null;
  const bg: BgConfig = {
    kind: dv.bg.kind,
    color: dv.bg.color || '#ffffff',
    angle: Number(dv.bg.angle) || 135,
    pattern: dv.bg.pattern || 'dots',
    image: dv.bg.image || '',
    overlay_alpha: Number(dv.bg.overlay_alpha) || 0,
  };
  if (dv.bg.kind === 'linear' || dv.bg.kind === 'radial') {
    const st = dv.bg.stops && dv.bg.stops.length === 2
      ? dv.bg.stops
      : ([[0, '#ffffff'], [1, '#dbeafe']] as [number, string][]);
    bg.stops = [
      [Number(st[0][0]) || 0, st[0][1]],
      [Number(st[1][0]) || 1, st[1][1]],
    ];
  }
  return bg;
}

export function buildLayersOut(dv: DesignState): Array<Record<string, unknown>> {
  const order = dv.order || [];
  return order.map((i, pos) => {
    const lp = dv.lprops[i] || ({} as Partial<LayerProps>);
    const d = dv.dpos[i] || [0, 0];
    const row: Record<string, unknown> = {
      i,
      z: pos,
      opacity: lp.opacity != null ? lp.opacity : 1,
      locked: !!lp.locked,
      visible: lp.visible !== false,
      blend: lp.blend || 'normal',
      dx: Math.round(d[0]),
      dy: Math.round(d[1]),
    };
    if (lp.fill) row.fill = lp.fill;
    return row;
  });
}

export function layerNameOf(i: number, n: Element | null): string {
  if (!n) return `图层${i}`;
  if (n.tagName === 'text') {
    const t = n.getAttribute('data-t');
    if (t) return t;
    const s = (n.textContent || '').trim().slice(0, 10);
    return s || '文字';
  }
  if (n.tagName === 'image') return '图片';
  const map: Record<string, string> = { rect: '矩形', circle: '圆', line: '线', path: '路径', g: '组' };
  return map[n.tagName] || n.tagName;
}
