/**
 * `#design` 业务动作层（渲染/载入/存稿/导出/素材选图/AI 生图/撤销重做）。
 */
import { getJSON, postJSON } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import {
  drawHandles,
  elById,
  mountSvgStage,
  paintBgParams,
  paintColorChips,
  paintLayers,
  paintProps,
  paintSpecs,
  paintTemplates,
  syncDesignUI,
} from './canvas';
import {
  DBG_LABEL,
  DSIZE,
  buildBgOut,
  buildLayersOut,
  snapDesign,
  specToMgSize,
  type BgConfig,
  type DesignPickTarget,
  type DesignSnapshot,
  type DesignState,
  type TemplateMeta,
} from './types';

interface CoreWin {
  state?: {
    root?: string;
    detailPath?: string;
    articles?: Array<{ path: string; title?: string }>;
  };
  loadArticles?: () => Promise<void>;
  waitForJob?: (id: string) => Promise<{ status?: string; error?: string; result?: Record<string, unknown> }>;
  mgLoad?: () => Promise<void>;
  MG?: { mountDrawer: (opts: Record<string, unknown>) => void };
  __ms?: {
    drafts?: {
      scheduleSave: (k: string, fn: () => Record<string, unknown>, ms: number) => void;
      remove: (k: string) => Promise<void>;
      flushSync?: (cat: string) => void;
    };
  };
}

const cw = (): CoreWin => (typeof window !== 'undefined' ? (window as unknown as CoreWin) : {});
const errMsg = (err: unknown): string => (err instanceof Error ? err.message : String(err));

export function setDesignStatus(dv: DesignState, st: DesignState['st']): void {
  dv.st = st;
  syncDesignUI(dv);
}

export function commitDesign(dv: DesignState, pre: DesignSnapshot): void {
  dv.undo.push(pre);
  if (dv.undo.length > 50) dv.undo.shift();
  dv.redo = [];
  dv.dirty = true;
  setDesignStatus(dv, 'ready');
  const w = cw();
  if (w.__ms?.drafts && dv.art) {
    const k = `design:${w.state?.root || ''}:${dv.art}:${dv.spec}`;
    w.__ms.drafts.scheduleSave(
      k,
      () => {
        const sn = snapDesign(dv);
        sn.s = '';
        return {
          kind: 'design',
          root: w.state?.root || '',
          path: dv.art,
          content: JSON.stringify(sn),
          hasBinaryBg: Boolean(dv.bg?.kind === 'image' && String(dv.bg.image || '').startsWith('data:image')),
        };
      },
      1000,
    );
  }
}

export function restoreDesign(dv: DesignState, s: DesignSnapshot): void {
  dv.params = { ...s.p };
  dv.svg = s.s;
  dv.dpos = JSON.parse(s.dp) as Record<number, [number, number]>;
  dv.order = s.o ? s.o.slice() : null;
  dv.spec = s.spec;
  dv.bg = s.bg ? (JSON.parse(JSON.stringify(s.bg)) as BgConfig) : null;
  dv.lprops = s.lp ? (JSON.parse(JSON.stringify(s.lp)) as DesignState['lprops']) : {};
  dv.matIds = { ...(s.mi || {}) };
  dv.sel = -1;
  mountSvgStage(dv, (st) => setDesignStatus(dv, st));
  syncDesignUI(dv);
}

export function travelHistory(dv: DesignState, back: boolean): void {
  if (dv.st !== 'ready') return;
  const src = back ? dv.undo : dv.redo;
  if (!src.length) return;
  dv.q++;
  (back ? dv.redo : dv.undo).push(snapDesign(dv));
  const next = src.pop();
  if (next) restoreDesign(dv, next);
  dv.dirty = true;
  setDesignStatus(dv, 'ready');
}

export function selectLayer(dv: DesignState, i: number): void {
  dv.sel = i;
  drawHandles(dv);
  const fwd = elById<HTMLButtonElement>('dv-fwd');
  const bwd = elById<HTMLButtonElement>('dv-bwd');
  if (fwd) fwd.disabled = i < 0;
  if (bwd) bwd.disabled = i < 0;
  paintLayers(dv);
  paintProps(dv);
}

export function moveLayer(dv: DesignState, dir: number): void {
  if (dv.sel < 0 || !dv.order) return;
  const o = dv.order;
  const at = o.indexOf(dv.sel);
  const to = at + dir;
  if (at < 0 || to < 0 || to >= o.length) return;
  const pre = snapDesign(dv);
  o.splice(to, 0, o.splice(at, 1)[0]);
  commitDesign(dv, pre);
  mountSvgStage(dv, (st) => setDesignStatus(dv, st));
  selectLayer(dv, dv.sel);
}

export function scheduleRender(dv: DesignState): void {
  if (dv.timer) clearTimeout(dv.timer);
  dv.timer = setTimeout(() => void renderDesignNow(dv), 300);
}

export async function renderDesignNow(dv: DesignState): Promise<void> {
  if (!dv.art) return;
  const n = ++dv.q;
  try {
    const r = await postJSON<{ svg: string; params?: Record<string, unknown> }>('/api/visual/render', {
      confirm: true,
      template: dv.tpl,
      params: dv.params,
      spec: dv.spec,
      article: dv.art,
      background: buildBgOut(dv),
    });
    if (n !== dv.q) return;
    dv.svg = r.svg;
    if (r.params) dv.params = { ...dv.params, ...r.params };
    mountSvgStage(dv, (st) => setDesignStatus(dv, st));
    setDesignStatus(dv, 'ready');
  } catch (err) {
    if (dv.svg) mountSvgStage(dv, (st) => setDesignStatus(dv, st));
    showToast(`渲染失败：${errMsg(err)}`, 'err');
  }
}

export async function loadDesign(dv: DesignState): Promise<void> {
  const path = elById<HTMLSelectElement>('dv-art')?.value || '';
  if (!path) {
    showToast('先选择文章', 'info');
    return;
  }
  const gen = ++dv.loadGen;
  dv.art = path;
  dv.loadedOnce = true;
  setDesignStatus(dv, 'loading');
  try {
    let d: Record<string, unknown> = await getJSON<Record<string, unknown>>(
      `/api/visual/design?article=${encodeURIComponent(path)}&optional=1`,
    ).catch((err) => {
      if (!/无设计稿|HTTP 404/.test(errMsg(err))) throw err;
      return { exists: false };
    });
    if (d && d.exists === false) {
      d = await postJSON<Record<string, unknown>>('/api/visual/render', {
        confirm: true,
        template: 'xhs-card',
        spec: dv.spec,
        article: path,
      });
    }
    if (gen !== dv.loadGen) return;
    dv.tpl = String(d.template || 'xhs-card');
    dv.kind = String(d.kind || 'social');
    dv.spec = String(d.spec || dv.spec);
    dv.params = { ...((d.params as Record<string, unknown>) || {}) };
    dv.svg = String(d.svg || '');
    dv.dpos = {};
    dv.order = null;
    dv.sel = -1;
    dv.undo = [];
    dv.redo = [];
    dv.dirty = false;
    dv.matIds = {};
    dv.bg = d.background && typeof d.background === 'object' && (d.background as BgConfig).kind
      ? (d.background as BgConfig)
      : null;
    dv.lprops = {};
    const elems = Array.isArray(d.elements) ? (d.elements as Array<Record<string, unknown>>) : [];
    for (const rw of elems) {
      const i = Number(rw.i);
      dv.lprops[i] = {
        opacity: rw.opacity != null ? Number(rw.opacity) : 1,
        locked: Boolean(rw.locked),
        visible: rw.visible !== false,
        blend: String(rw.blend || 'normal'),
        fill: String(rw.fill || ''),
      };
      if (rw.dx || rw.dy) dv.dpos[i] = [Number(rw.dx) || 0, Number(rw.dy) || 0];
    }
    const zs = elems.slice().sort((a, b) => Number(a.z) - Number(b.z)).map((rw) => Number(rw.i));
    if (zs.length) dv.order = zs;
    paintTemplates(dv);
    paintSpecs(dv);
    mountSvgStage(dv, (st) => setDesignStatus(dv, st));
    setDesignStatus(dv, 'ready');
  } catch (err) {
    setDesignStatus(dv, 'idle');
    showToast(`载入失败：${errMsg(err)}`, 'err');
  }
}

export async function saveDesign(dv: DesignState): Promise<void> {
  if (!dv.art) return;
  setDesignStatus(dv, 'saving');
  try {
    await postJSON('/api/visual/save', {
      confirm: true,
      article: dv.art,
      kind: dv.kind,
      template: dv.tpl,
      params: dv.params,
      spec: dv.spec,
      svg: dv.svg,
      background: buildBgOut(dv),
      elements: buildLayersOut(dv),
    });
    dv.dirty = false;
    const w = cw();
    if (w.__ms?.drafts && dv.art) {
      void w.__ms.drafts.remove(`design:${w.state?.root || ''}:${dv.art}:${dv.spec}`).catch(() => {});
    }
    setDesignStatus(dv, 'ready');
    showToast('已存稿（版本池先行）', 'ok');
  } catch (err) {
    setDesignStatus(dv, 'ready');
    showToast(`存稿失败：${errMsg(err)}`, 'err');
  }
}

function rasterizeSvg(svg: string, w: number, h: number, name: string): Promise<void> {
  return new Promise((res, rej) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      c.width = w;
      c.height = h;
      c.getContext('2d')?.drawImage(img, 0, 0, w, h);
      c.toBlob((b) => {
        if (!b) return rej(new Error('A 路光栅失败'));
        const fr = new FileReader();
        fr.onload = () => {
          const a = document.createElement('a');
          a.href = String(fr.result);
          a.download = name;
          a.click();
          res();
        };
        fr.onerror = () => rej(new Error('A 路光栅失败'));
        fr.readAsDataURL(b);
      }, 'image/png');
    };
    img.onerror = () => rej(new Error('A 路光栅失败'));
    img.src = `data:image/svg+xml,${encodeURIComponent(svg)}`;
  });
}

export async function exportDesign(dv: DesignState): Promise<void> {
  const modal = elById('dv-ex');
  if (modal) modal.hidden = true;
  const all = document.querySelector('#dv-ex-specs .is-active')?.getAttribute('data-exspec') === 'all';
  const route = document.querySelector('#dv-ex-route .is-active')?.getAttribute('data-exroute') || 'b';
  const specs = all ? dv.specs : [dv.spec];
  setDesignStatus(dv, 'exporting');
  try {
    if (route === 'a') {
      const stem = dv.art.replace(/^.*\//, '').replace(/\.md$/i, '');
      for (const sp of specs) {
        const cur = sp === dv.spec;
        const r = cur
          ? { svg: dv.svg }
          : await postJSON<{ svg: string }>('/api/visual/render', {
            confirm: true, template: dv.tpl, params: dv.params, spec: sp, article: dv.art, background: buildBgOut(dv),
          });
        const wh = cur ? [dv.w, dv.h] : (DSIZE[sp] || [1080, 1080]);
        await rasterizeSvg(r.svg, wh[0], wh[1], `${stem}.${cur ? 'social' : sp}.png`);
      }
      showToast(`已导出 PNG×${specs.length}（浏览器下载目录）`, 'ok');
    } else {
      if (dv.dirty) await saveDesign(dv);
      for (const sp of specs) {
        if (sp !== dv.spec) {
          await postJSON('/api/visual/save', {
            confirm: true, article: dv.art, kind: dv.kind, template: dv.tpl, params: dv.params, spec: sp,
          });
        }
        const d = await postJSON<{ job_id: string }>('/api/visual/export', {
          confirm: true, article: dv.art, kind: dv.kind,
        });
        const waitFn = cw().waitForJob;
        if (!waitFn) throw new Error('任务轮询器未就绪');
        const job = await waitFn(d.job_id);
        const rr = job.result || {};
        if (job.status === 'failed' || rr.ok === false) throw new Error(String(rr.error || job.error || '导出失败'));
        const sz = Array.isArray(rr.size) ? `${rr.size[0]}×${rr.size[1]}` : '';
        showToast(`已导出：${String(rr.png || '').split('/').pop()} ${sz}（在文章旁 .design/ 目录）`, 'ok');
      }
    }
  } catch (err) {
    showToast(`导出失败：${errMsg(err)}`, 'err');
  }
  setDesignStatus(dv, 'ready');
}

export async function loadSlots(dv: DesignState): Promise<void> {
  try {
    const d = await getJSON<{ items?: TemplateMeta[]; slot_hexes?: Record<string, string> }>('/api/visual/templates');
    dv.slotHexes = d.slot_hexes || {};
    dv.tpls = d.items || [];
    dv.slots = dv.tpls[0]?.color_slots || Object.keys(dv.slotHexes);
    for (const m of dv.tpls) dv.tmeta[m.id] = m;
    dv.slotFail = '';
    dv.tplFail = '';
    paintTemplates(dv);
  } catch (err) {
    dv.slotFail = errMsg(err) || '服务未响应';
    dv.tplFail = dv.slotFail;
  }
  try {
    dv.recent = JSON.parse(localStorage.getItem('musespiral-dv-recent') || '[]') as string[];
  } catch { /* ignore */ }
}

export function addRecentSlot(dv: DesignState, s: string): void {
  dv.recent = [s, ...dv.recent.filter((x) => x !== s)].slice(0, 5);
  try {
    localStorage.setItem('musespiral-dv-recent', JSON.stringify(dv.recent));
  } catch { /* ignore */ }
}

export async function loadPickMaterials(): Promise<void> {
  const grid = elById('dv-pick-grid');
  if (!grid) return;
  try {
    const d = await getJSON<{ items?: Array<{ id: string; type: string; title?: string }> }>('/api/materials?type=image&limit=60');
    const items = (d.items || []).filter((m) => m.type === 'image');
    grid.innerHTML = items.length
      ? items.map((m) => `<button class="dv-pick-cell" data-dpick="${escHtml(m.id)}"><img loading="lazy" src="/api/materials/file?id=${encodeURIComponent(m.id)}&variant=thumb" alt=""><span>${escHtml(m.title || m.id)}</span></button>`).join('')
      : '<p class="dv-hint">暂无图片素材——用左下「上传本机图」或去素材库导入。</p>';
  } catch (err) {
    grid.innerHTML = `<p class="dv-hint">加载失败：${escHtml(errMsg(err))}</p>`;
  }
}

export async function fetchMaterialDataUrl(id: string): Promise<string> {
  const res = await fetch(`/api/materials/file?id=${encodeURIComponent(id)}&variant=full`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const blob = await res.blob();
  return new Promise((res2, rej2) => {
    const fr = new FileReader();
    fr.onload = () => res2(String(fr.result));
    fr.onerror = () => rej2(new Error('读取失败'));
    fr.readAsDataURL(blob);
  });
}

export function assignImage(dv: DesignState, dataUrl: string, matId: string, target: DesignPickTarget | null): void {
  const modal = elById('dv-pick');
  if (modal) modal.hidden = true;
  const tg = target || dv.pick;
  if (!tg) return;
  const pre = snapDesign(dv);
  if (tg.mode === 'bg') {
    dv.bg = dv.bg || { kind: 'image' };
    dv.bg.kind = 'image';
    dv.bg.image = dataUrl;
    dv.bg.color = dv.bg.color || '#000000';
    dv.bg.overlay_alpha = dv.bg.overlay_alpha == null ? 0.35 : dv.bg.overlay_alpha;
    if (matId) dv.matIds.bg = matId;
    else delete dv.matIds.bg;
    paintBgParams(dv);
  } else {
    const key = tg.slot;
    const v = dv.params[key];
    const cur = v && typeof v === 'object' ? (v as Record<string, unknown>) : { fit: 'cover', mask: 'none' };
    dv.params[key] = { ...cur, src: dataUrl };
    if (matId) dv.matIds[`slot:${key}`] = matId;
    else delete dv.matIds[`slot:${key}`];
    paintProps(dv);
  }
  commitDesign(dv, pre);
  scheduleRender(dv);
}

export function openGenDrawer(dv: DesignState, mode: string, slot: string, baseMaterialId: string): void {
  if (!dv.art) {
    showToast('先载入设计稿再生成图片', 'info');
    return;
  }
  const target: DesignPickTarget = { mode: mode || 'slot', slot: slot || '', art: dv.art, tpl: dv.tpl, loadGen: dv.loadGen };
  const w = cw();
  if (!w.mgLoad) {
    showToast('生图面板装载器未就绪', 'err');
    return;
  }
  void w.mgLoad()
    .then(() => {
      const opts: Record<string, unknown> = {
        context: 'design',
        size: specToMgSize(dv.spec),
        onAdopt: async (ad: { id?: string } | null) => {
          if (!ad?.id) return;
          if (target.loadGen !== dv.loadGen || target.art !== dv.art) {
            showToast('图片已存入素材库（原设计稿已切换，未自动填入）', 'info');
            return;
          }
          const url = await fetchMaterialDataUrl(ad.id);
          if (target.loadGen !== dv.loadGen || target.art !== dv.art) {
            showToast('图片已存入素材库（原设计稿已切换，未自动填入）', 'info');
            return;
          }
          assignImage(dv, url, ad.id, target);
          showToast('已填入画布（⌘Z 可撤回）', 'ok');
        },
      };
      if (baseMaterialId) opts.baseMaterialId = baseMaterialId;
      w.MG?.mountDrawer(opts);
    })
    .catch((err) => showToast(`生图面板装载失败：${errMsg(err)}`, 'err'));
}

export function setBgKind(dv: DesignState, kind: string): void {
  const allowed = dv.tmeta[dv.tpl]?.backgrounds || ['solid'];
  if (!allowed.includes(kind)) {
    showToast(`当前模板不允许${DBG_LABEL[kind] || kind}背景`, 'info');
    return;
  }
  const pre = snapDesign(dv);
  if (!dv.bg || dv.bg.kind !== kind) {
    dv.bg = dv.bg || { kind };
    dv.bg.kind = kind;
    if ((kind === 'linear' || kind === 'radial') && (!dv.bg.stops || dv.bg.stops.length !== 2)) {
      dv.bg.stops = [[0, '#ffffff'], [1, '#dbeafe']];
    }
    if (kind === 'image') {
      dv.bg.color = dv.bg.color || '#000000';
      dv.bg.overlay_alpha = dv.bg.overlay_alpha == null ? 0.35 : dv.bg.overlay_alpha;
    }
  }
  commitDesign(dv, pre);
  paintBgParams(dv);
  scheduleRender(dv);
}

export function updateBgParam(dv: DesignState, name: string, val: string): void {
  if (!dv.bg) return;
  const pre = snapDesign(dv);
  if (name === 's0' || name === 's1') {
    if (!dv.bg.stops || dv.bg.stops.length !== 2) dv.bg.stops = [[0, '#ffffff'], [1, '#dbeafe']];
    const idx = name === 's0' ? 0 : 1;
    dv.bg.stops[idx] = [Number(dv.bg.stops[idx][0]) || 0, val];
  } else if (name === 'overlay_alpha' || name === 'angle') {
    dv.bg[name] = Number(val) || 0;
  } else {
    (dv.bg as unknown as Record<string, unknown>)[name] = val;
  }
  commitDesign(dv, pre);
  scheduleRender(dv);
}

export async function fillArticleSelect(dv: DesignState): Promise<void> {
  const w = cw();
  if (w.loadArticles) await w.loadArticles();
  const sel = elById<HTMLSelectElement>('dv-art');
  if (!sel) return;
  const cur = sel.value;
  const articles = w.state?.articles || [];
  sel.innerHTML = `<option value="">选择文章…</option>${articles.map((a) => `<option value="${escHtml(a.path)}">${escHtml(a.title || a.path)}</option>`).join('')}`;
  if (cur) sel.value = cur;
  const dl = elById('dv-art-list');
  if (dl) {
    dl.innerHTML = articles.map((a) => `<option value="${escHtml(a.title || a.path)}">${escHtml(a.path)}</option>`).join('');
    const flt = elById<HTMLInputElement>('dv-art-filter') as (HTMLInputElement & { _bound?: number }) | null;
    if (flt && !flt._bound) {
      flt._bound = 1;
      flt.addEventListener('input', () => {
        const q = flt.value.trim().toLowerCase();
        const found = articles.find((a) => String(a.title || a.path).toLowerCase().includes(q));
        if (found) sel.value = found.path;
      });
      flt.addEventListener('change', () => {
        const q = flt.value.trim();
        const found = articles.find((a) => String(a.title || a.path) === q || String(a.path) === q);
        if (found) {
          sel.value = found.path;
          void loadDesign(dv);
        }
      });
    }
  }
}

export async function enterDesign(dv: DesignState): Promise<void> {
  await fillArticleSelect(dv);
  await loadSlots(dv);
  paintColorChips(dv);
  paintBgParams(dv);
  const hp = new URLSearchParams((location.hash || '').split('?')[1] || '').get('article');
  if (dv.loadedOnce && (!hp || hp === dv.art)) return;
  const sel = elById<HTMLSelectElement>('dv-art');
  const path = hp || cw().state?.detailPath || sel?.options[1]?.value || '';
  if (path && sel) {
    sel.value = path;
    void loadDesign(dv);
  }
}
