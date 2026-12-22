/**
 * `#design` 视图纯 TS 入口（ENG-03 Slice 2，彻底退役旧壳 ui_src/views/design.js）。
 *
 * 挂载流程：
 *   1. 若 `#view-design` 尚无骨架，注入 `DESIGN_VIEW_HTML` 并补齐图标（`mountChrome`）；
 *   2. 绑定单图画布事件、图层拖拽、属性面板、导出/选图弹层与 ⌘Z/Esc 快捷键；
 *   3. 挂接 `mountDesignWorkbench()` 五模式壳（single / crop / deck / video / compare）；
 *   4. 执行 `enterDesign(dv)` 拉取文章列表、模板/色槽并按 hash/默认加载首篇。
 */
import { showToast } from '../../core/dom';
import { mountDesignWorkbench } from '../design_workbench';
import {
  addRecentSlot,
  assignImage,
  commitDesign,
  enterDesign,
  exportDesign,
  fetchMaterialDataUrl,
  loadDesign,
  loadPickMaterials,
  loadSlots,
  moveLayer,
  openGenDrawer,
  saveDesign,
  scheduleRender,
  selectLayer,
  setBgKind,
  setDesignStatus,
  travelHistory,
  updateBgParam,
} from './actions';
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
  selNode,
} from './canvas';
import { DESIGN_VIEW_HTML } from './template';
import { createInitialDesignState, ensureLayerProps, snapDesign, type DesignState } from './types';
import './design.css';

interface WinExt {
  mountChrome?: () => void;
  dvSlotsRetry?: () => Promise<void>;
  __ms?: {
    dirty?: {
      register: (id: string, spec: { category: string; label: string; isDirty: () => boolean; flush: () => void }) => void;
    };
    drafts?: { flushSync?: (cat: string) => void };
  };
}

let dvState: DesignState | null = null;
let bound = false;

function applySpec(dv: DesignState, spec: string): void {
  if (!dv.specs.includes(spec)) return;
  dv.dpos = {};
  dv.order = null;
  dv.sel = -1;
  dv.spec = spec;
  dv.dirty = true;
  selectLayer(dv, -1);
  setDesignStatus(dv, 'loading');
  scheduleRender(dv);
}

function setSpec(dv: DesignState, spec: string): void {
  if (spec === dv.spec) return;
  if (dv.dirty) {
    dv.pendSpec = spec;
    const sw = elById('dv-sw');
    if (sw) sw.hidden = false;
    return;
  }
  applySpec(dv, spec);
}

function setTemplate(dv: DesignState, id: string): void {
  if (id === dv.tpl) return;
  const m = dv.tmeta[id];
  if (!m) return;
  if (dv.dirty) {
    showToast('先存稿再换模板', 'info');
    return;
  }
  const pre = snapDesign(dv);
  dv.loadGen++;
  dv.tpl = id;
  dv.kind = m.kind;
  dv.params = {};
  dv.bg = null;
  dv.lprops = {};
  dv.dpos = {};
  dv.order = null;
  dv.sel = -1;
  dv.matIds = {};
  dv.spec = m.specs && m.specs.includes(dv.spec) ? dv.spec : (m.specs?.[0] || dv.spec);
  paintTemplates(dv);
  paintSpecs(dv);
  commitDesign(dv, pre);
  selectLayer(dv, -1);
  setDesignStatus(dv, 'loading');
  scheduleRender(dv);
}

function rowDrop(dv: DesignState, target: number, before: boolean): void {
  const o = dv.order || [];
  if (dv.dragRow == null) return;
  const src = o.indexOf(dv.dragRow);
  let tgt = o.indexOf(target);
  if (src < 0 || tgt < 0 || src === tgt) return;
  const pre = snapDesign(dv);
  o.splice(src, 1);
  tgt = o.indexOf(target);
  o.splice(before ? tgt : tgt + 1, 0, dv.dragRow);
  commitDesign(dv, pre);
  mountSvgStage(dv, (st) => setDesignStatus(dv, st));
  selectLayer(dv, dv.dragRow);
}

function bindEvents(view: HTMLElement, dv: DesignState): void {
  const stage = elById('dv-stage');
  stage?.addEventListener('pointerdown', (e) => {
    if (dv.st !== 'ready') return;
    const svgEl = stage.querySelector('svg');
    if (!svgEl) return;
    dv.k = svgEl.getBoundingClientRect().width / (dv.w || 1) || 1;
    const n = (e.target as Element | null)?.closest('[data-o]');
    if (!n) {
      selectLayer(dv, -1);
      return;
    }
    const i = Number(n.getAttribute('data-o'));
    if (dv.sel !== i) selectLayer(dv, i);
    if (dv.lprops[i]?.locked) {
      showToast('图层已锁定（图层列表解锁后可编辑）', 'info');
      return;
    }
    dv.drag = { n, i, sx: e.clientX, sy: e.clientY, moved: false, pre: snapDesign(dv) };
    (n as Element & { setPointerCapture?: (id: number) => void }).setPointerCapture?.(e.pointerId);
    e.preventDefault();
  });

  stage?.addEventListener('pointermove', (e) => {
    if (!dv.drag) return;
    const d = dv.drag;
    const dx = e.clientX - d.sx;
    const dy = e.clientY - d.sy;
    if (!d.moved && Math.abs(dx) < 3 && Math.abs(dy) < 3) return;
    if (!d.moved) {
      d.moved = true;
      d.n.classList.add('dv-drag');
    }
    const gx = Math.round(dx / dv.k / 8) * 8;
    const gy = Math.round(dy / dv.k / 8) * 8;
    d.gx = gx;
    d.gy = gy;
    d.n.setAttribute('transform', `translate(${gx},${gy})`);
  });

  stage?.addEventListener('pointerup', () => {
    if (!dv.drag) return;
    const d = dv.drag;
    dv.drag = null;
    d.n.classList.remove('dv-drag');
    if (!d.moved) return;
    if (d.gx || d.gy) {
      dv.dpos[d.i] = [d.gx || 0, d.gy || 0];
      commitDesign(dv, d.pre);
    } else {
      d.n.removeAttribute('transform');
    }
    drawHandles(dv);
  });

  stage?.addEventListener('dblclick', (e) => {
    if (dv.st !== 'ready') return;
    const n = (e.target as Element | null)?.closest('[data-t]') as SVGGraphicsElement | null;
    const svgEl = stage.querySelector('svg');
    const wrap = elById('dv-wrap');
    const tin = elById<HTMLInputElement>('dv-tin');
    if (!n || !svgEl || !wrap || !tin) return;
    const key = n.getAttribute('data-t') || '';
    const s = svgEl.getBoundingClientRect();
    const r = wrap.getBoundingClientRect();
    const b = n.getBBox();
    const k = s.width / (dv.w || 1);
    tin.style.left = `${s.left - r.left + b.x * k}px`;
    tin.style.top = `${s.top - r.top + (b.y + b.height) * k + 4}px`;
    tin.style.width = `${Math.max(140, b.width * k + 28)}px`;
    tin.setAttribute('data-dtk', key);
    tin.value = String(dv.params[key] ?? '');
    tin.hidden = false;
    tin.focus();
    tin.select();
  });

  const tin = elById<HTMLInputElement>('dv-tin');
  tin?.addEventListener('keydown', (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Enter') tin.blur();
    else if (e.key === 'Escape') {
      tin.removeAttribute('data-dtk');
      tin.hidden = true;
    }
  });
  tin?.addEventListener('blur', () => {
    const key = tin.getAttribute('data-dtk');
    tin.hidden = true;
    if (!key) return;
    tin.removeAttribute('data-dtk');
    const v = tin.value;
    if (String(dv.params[key] ?? '') === v) return;
    const pre = snapDesign(dv);
    dv.params[key] = v;
    commitDesign(dv, pre);
    scheduleRender(dv);
  });

  view.addEventListener('click', (e) => {
    const t = e.target as HTMLElement | null;
    if (!t) return;
    if (t.classList.contains('modal-overlay')) {
      t.hidden = true;
      dv.pendSpec = '';
      dv.pick = null;
      return;
    }
    const b = t.closest<HTMLElement>(
      '[data-dspec],[data-dslot],[data-dfs],[data-dal],[data-exspec],[data-exroute],[data-dtpl],[data-dbgt],[data-dvpat],[data-dleye],[data-dlok],[data-lrow],[data-dvfit],[data-dvmask],[data-dvblend],[data-dvpick],[data-dvgen]',
    );
    if (!b) return;
    if (b.hasAttribute('data-dvgen')) {
      openGenDrawer(dv, b.getAttribute('data-dvgen') || 'slot', b.getAttribute('data-dvslot') || '', b.getAttribute('data-dvbase') || '');
      return;
    }
    if (b.hasAttribute('data-dspec')) return setSpec(dv, b.getAttribute('data-dspec') || '');
    if (b.hasAttribute('data-dtpl')) return setTemplate(dv, b.getAttribute('data-dtpl') || '');
    if (b.hasAttribute('data-exspec') || b.hasAttribute('data-exroute')) {
      b.parentElement?.querySelectorAll('.chip').forEach((c) => c.classList.toggle('is-active', c === b));
      return;
    }
    if (b.hasAttribute('data-dbgt')) return setBgKind(dv, b.getAttribute('data-dbgt') || 'solid');
    if (b.hasAttribute('data-dvpat')) {
      if (dv.bg) {
        const pre = snapDesign(dv);
        dv.bg.pattern = b.getAttribute('data-dvpat') || 'dots';
        commitDesign(dv, pre);
        paintBgParams(dv);
        scheduleRender(dv);
      }
      return;
    }
    if (b.hasAttribute('data-dleye')) {
      const i = Number(b.getAttribute('data-dleye'));
      const pre = snapDesign(dv);
      const lp = ensureLayerProps(dv, i);
      lp.visible = lp.visible === false;
      const n = elById('dv-stage')?.querySelector(`[data-o="${i}"]`) as SVGElement | null;
      if (n) n.style.display = lp.visible === false ? 'none' : '';
      commitDesign(dv, pre);
      paintLayers(dv);
      return;
    }
    if (b.hasAttribute('data-dlok')) {
      const i = Number(b.getAttribute('data-dlok'));
      const pre = snapDesign(dv);
      const lp = ensureLayerProps(dv, i);
      lp.locked = !lp.locked;
      commitDesign(dv, pre);
      paintLayers(dv);
      return;
    }
    if (b.hasAttribute('data-lrow')) return selectLayer(dv, Number(b.getAttribute('data-lrow')));
    if (b.hasAttribute('data-dvfit')) {
      const fk = b.getAttribute('data-dvfit') || '';
      const fv = b.getAttribute('data-fv') || 'cover';
      const cur = (dv.params[fk] && typeof dv.params[fk] === 'object' ? dv.params[fk] : {}) as Record<string, unknown>;
      dv.params[fk] = { ...cur, fit: fv };
      commitDesign(dv, snapDesign(dv));
      paintProps(dv);
      scheduleRender(dv);
      return;
    }
    if (b.hasAttribute('data-dvmask')) {
      const mk = b.getAttribute('data-dvmask') || '';
      const mv = b.getAttribute('data-fv') || 'none';
      const cur = (dv.params[mk] && typeof dv.params[mk] === 'object' ? dv.params[mk] : {}) as Record<string, unknown>;
      dv.params[mk] = { ...cur, mask: mv };
      commitDesign(dv, snapDesign(dv));
      paintProps(dv);
      scheduleRender(dv);
      return;
    }
    if (b.hasAttribute('data-dvblend')) {
      if (dv.sel >= 0) {
        const pre = snapDesign(dv);
        const lp = ensureLayerProps(dv, dv.sel);
        lp.blend = b.getAttribute('data-dvblend') || 'normal';
        selNode(dv)?.setAttribute('style', `mix-blend-mode:${lp.blend}`);
        commitDesign(dv, pre);
        paintProps(dv);
      }
      return;
    }
    if (b.hasAttribute('data-dvpick')) {
      dv.pick = { mode: b.getAttribute('data-dvpick') || 'slot', slot: b.getAttribute('data-dvslot') || '' };
      const pm = elById('dv-pick');
      if (pm) pm.hidden = false;
      void loadPickMaterials();
      return;
    }
    const key = b.hasAttribute('data-dslot') ? 'background_slot' : b.hasAttribute('data-dfs') ? 'font_size' : 'align';
    const v = b.getAttribute('data-dslot') || b.getAttribute('data-dfs') || b.getAttribute('data-dal') || '';
    if (v === dv.params[key]) return;
    const pre = snapDesign(dv);
    dv.params[key] = v;
    if (key === 'background_slot') {
      addRecentSlot(dv, v);
      paintColorChips(dv);
    }
    commitDesign(dv, pre);
    scheduleRender(dv);
  });

  view.addEventListener('input', (e) => {
    const el = e.target as HTMLInputElement | null;
    if (!el) return;
    if (el.id === 'dv-prop-text') {
      const key = el.getAttribute('data-dvkey') || '';
      if (!key || !(key in dv.params)) return;
      const pre = snapDesign(dv);
      dv.params[key] = el.value;
      commitDesign(dv, pre);
      scheduleRender(dv);
      return;
    }
    if (el.id === 'dv-prop-fill') {
      const n = selNode(dv);
      if (n && dv.sel >= 0) {
        const pre = snapDesign(dv);
        ensureLayerProps(dv, dv.sel).fill = el.value;
        n.setAttribute('fill', el.value);
        commitDesign(dv, pre);
      }
      return;
    }
    if (el.id === 'dv-prop-op') {
      const n = selNode(dv);
      if (n && dv.sel >= 0) {
        const lp = ensureLayerProps(dv, dv.sel);
        lp.opacity = Number(el.value);
        n.setAttribute('opacity', String(lp.opacity));
      }
      return;
    }
    const bgk = el.getAttribute('data-dvbg');
    if (bgk) {
      updateBgParam(dv, bgk, el.value);
      if (bgk === 'overlay_alpha') {
        const sp = el.parentElement?.querySelector('.dv-lz');
        if (sp) sp.textContent = String(Math.round(Number(el.value) || 0));
      }
    }
  });

  const layers = elById('dv-layers');
  layers?.addEventListener('dragstart', (e) => {
    const row = (e.target as Element | null)?.closest('[data-lrow]');
    if (!row) return;
    dv.dragRow = Number(row.getAttribute('data-lrow'));
    if (e.dataTransfer) {
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', String(dv.dragRow)); } catch { /* ignore */ }
    }
  });
  layers?.addEventListener('dragover', (e) => {
    const row = (e.target as Element | null)?.closest('[data-lrow]');
    if ((row && dv.dragRow != null && Number(row.getAttribute('data-lrow')) !== dv.dragRow) || !row) e.preventDefault();
  });
  layers?.addEventListener('drop', (e) => {
    const row = (e.target as Element | null)?.closest('[data-lrow]');
    e.preventDefault();
    if (!row || dv.dragRow == null) return;
    const rect = row.getBoundingClientRect();
    rowDrop(dv, Number(row.getAttribute('data-lrow')), e.clientY < rect.top + rect.height / 2);
    dv.dragRow = null;
  });
  layers?.addEventListener('dragend', () => { dv.dragRow = null; });

  elById('dv-pick-grid')?.addEventListener('click', (e) => {
    const c = (e.target as Element | null)?.closest('[data-dpick]');
    if (!c) return;
    const id = c.getAttribute('data-dpick') || '';
    void fetchMaterialDataUrl(id)
      .then((url) => assignImage(dv, url, id, dv.pick))
      .catch((err) => showToast(`取图失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
  });
  elById('dv-pick-cancel')?.addEventListener('click', () => {
    const pm = elById('dv-pick');
    if (pm) pm.hidden = true;
    dv.pick = null;
  });
  elById('dv-pick-gen')?.addEventListener('click', () => {
    const p = dv.pick;
    const pm = elById('dv-pick');
    if (pm) pm.hidden = true;
    dv.pick = null;
    if (p) openGenDrawer(dv, p.mode, p.slot, '');
  });
  elById<HTMLInputElement>('dv-pick-file')?.addEventListener('change', function () {
    const f = this.files?.[0];
    this.value = '';
    if (!f) return;
    void fetch(`/api/materials/upload?confirm=1&name=${encodeURIComponent(f.name)}`, { method: 'POST', body: f })
      .then(async (res) => {
        const d = (await res.json().catch(() => ({}))) as { error?: string; dedup?: boolean; material?: { id?: string } };
        if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
        showToast(`已上传${d.dedup ? '（幂等命中）' : ''}`, 'ok');
        await loadPickMaterials();
        if (d.material?.id) {
          const url = await fetchMaterialDataUrl(d.material.id);
          assignImage(dv, url, d.material.id, dv.pick);
        }
      })
      .catch((err) => showToast(`上传失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
  });

  elById('dv-fwd')?.addEventListener('click', () => moveLayer(dv, 1));
  elById('dv-bwd')?.addEventListener('click', () => moveLayer(dv, -1));
  elById('dv-load-btn')?.addEventListener('click', () => void loadDesign(dv));
  elById('dv-empty-load')?.addEventListener('click', () => void loadDesign(dv));
  elById('dv-save-btn')?.addEventListener('click', () => void saveDesign(dv));
  elById('dv-export-btn')?.addEventListener('click', () => {
    const ex = elById('dv-ex');
    if (ex) ex.hidden = false;
  });
  elById<HTMLSelectElement>('dv-art')?.addEventListener('change', function () {
    if (dv.dirty) {
      showToast('先存稿再换文章', 'info');
      this.value = dv.art || '';
      return;
    }
    if (this.value) void loadDesign(dv);
  });
  elById('dv-sw-cancel')?.addEventListener('click', () => {
    const sw = elById('dv-sw');
    if (sw) sw.hidden = true;
    dv.pendSpec = '';
  });
  elById('dv-sw-drop')?.addEventListener('click', () => {
    const sw = elById('dv-sw');
    if (sw) sw.hidden = true;
    const s = dv.pendSpec;
    dv.pendSpec = '';
    applySpec(dv, s);
  });
  elById('dv-sw-save')?.addEventListener('click', () => {
    const s = dv.pendSpec;
    const sw = elById('dv-sw');
    if (sw) sw.hidden = true;
    dv.pendSpec = '';
    void saveDesign(dv).then(() => applySpec(dv, s));
  });
  elById('dv-ex-go')?.addEventListener('click', () => void exportDesign(dv));
  elById('dv-ex-cancel')?.addEventListener('click', () => {
    const ex = elById('dv-ex');
    if (ex) ex.hidden = true;
  });

  document.addEventListener('keydown', (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (view.hidden) return;
    if ((e.target as Element | null)?.closest?.('input,textarea,select')) return;
    const m = e.metaKey || e.ctrlKey;
    if (m && (e.key === 'z' || e.key === 'Z')) {
      e.preventDefault();
      travelHistory(dv, !e.shiftKey);
      return;
    }
    if (e.key === 'Escape') {
      const sw = elById('dv-sw');
      if (sw && !sw.hidden) { sw.hidden = true; dv.pendSpec = ''; return; }
      const ex = elById('dv-ex');
      if (ex && !ex.hidden) { ex.hidden = true; return; }
      const pm = elById('dv-pick');
      if (pm && !pm.hidden) { pm.hidden = true; dv.pick = null; return; }
      selectLayer(dv, -1);
    }
  });
}

export function mountDesignView(): void {
  const view = elById('view-design');
  if (!view) return;
  const win = window as unknown as WinExt;
  if (!view.querySelector('.dv-layout')) {
    view.innerHTML = DESIGN_VIEW_HTML;
    win.mountChrome?.();
  }
  if (!dvState) dvState = createInitialDesignState();
  const dv = dvState;
  win.dvSlotsRetry = async () => {
    await loadSlots(dv);
    paintColorChips(dv);
  };
  if (!bound) {
    bound = true;
    bindEvents(view, dv);
    win.__ms?.dirty?.register('design:canvas', {
      category: 'design',
      label: '视觉编辑未存稿',
      isDirty: () => Boolean(dv.dirty || dv.st === 'saving' || dv.st === 'exporting'),
      flush: () => win.__ms?.drafts?.flushSync?.('design'),
    });
  }
  mountDesignWorkbench();
  void enterDesign(dv);
}
