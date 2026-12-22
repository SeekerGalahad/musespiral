/**
 * `#material` 视图交互事件处理模块（从 `material/index.ts` 拆分，守 ≤ 500L 工程红线）。
 * 负责主区域点击委托与 `J / K / X / S / E / Space / B / W / [` 键盘分诊快捷键。
 */

import { showToast } from '../../core/dom';
import { stagingTray } from '../../core/staging_tray';
import type { MaterialApiClient, MaterialTriage } from './api';
import { runMaterialSelectionAction, runMaterialVideoRegister } from './batch_actions';
import type { MaterialDrawerHandle } from './drawer';
import type {
  DisplayEntry,
  MaterialDomain,
  MaterialSearchMode,
  MaterialStore,
  MaterialTab,
  MaterialViewMode,
} from './store';
import type { VirtualListHandle } from './virtual_list';

type MediaModalsModule = typeof import('./media_modals');

export interface MaterialEventsContext {
  host: HTMLElement;
  root: HTMLElement;
  gridEl: HTMLElement;
  searchEl: HTMLInputElement;
  importPopEl: HTMLElement;
  menuEl: HTMLElement;
  kbdModalEl: HTMLElement;
  fileInput: HTMLInputElement;
  api: MaterialApiClient;
  store: MaterialStore;
  drawer: MaterialDrawerHandle;
  vlist: VirtualListHandle<DisplayEntry>;
  isHostVisible: (host: HTMLElement) => boolean;
  isDestroyed: () => boolean;
  isLightboxOpen: () => boolean;
  getRailCollapsed: () => boolean;
  setRailCollapsed: (v: boolean) => void;
  getWideFolio: () => boolean;
  setWideFolio: (v: boolean) => void;
  setShowAllSources: (v: boolean) => void;
  setShowAllTags: (v: boolean) => void;
  isBatchDeleteArmed: () => boolean;
  setBatchDeleteArmed: (v: boolean) => void;
  loadMediaModals: () => Promise<MediaModalsModule>;
  loadFacets: () => Promise<void>;
  loadList: (opts?: { invalidate?: boolean }) => Promise<void>;
  handleTriage: (id: string, changes: Partial<MaterialTriage>) => Promise<void>;
  handleDelete: (id: string) => Promise<void>;
  handleDraft: (uri: string) => Promise<void>;
  openDrawer: (id: string) => void;
  openLightbox: (id: string) => Promise<void>;
  openContextMenu: (anchor: HTMLElement, id: string) => void;
  closeContextMenu: () => void;
  syncUrlHash: () => void;
  repaint: () => void;
}

export function createMaterialClickHandler(ctx: MaterialEventsContext): (ev: MouseEvent) => void {
  return (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement | null;
    if (!target) return;

    if (!ctx.menuEl.hidden && !target.closest('[data-m2-menu]') && !target.closest('[data-m2-act="more"]')) {
      ctx.closeContextMenu();
    }
    if (!ctx.importPopEl.hidden && !target.closest('[data-m2-import-pop]') && !target.closest('[data-m2-top="import-toggle"]')) {
      ctx.importPopEl.hidden = true;
    }
    if (!ctx.kbdModalEl.hidden && (target === ctx.kbdModalEl || target.closest('[data-m2-kbd-close]'))) {
      ctx.kbdModalEl.hidden = true;
      return;
    }

    const mi = target.closest<HTMLElement>('[data-m2-mi]');
    if (mi) {
      const act = mi.getAttribute('data-m2-mi');
      const mid = mi.getAttribute('data-mid') ?? '';
      const mat = ctx.store.findById(mid);
      ctx.closeContextMenu();
      if (!mat) return;
      if (act === 'open') ctx.openDrawer(mid);
      else if (act === 'star') void ctx.handleTriage(mid, { starred: !mat.triage?.starred });
      else if (act === 'read') void ctx.handleTriage(mid, { read: !mat.triage?.read });
      else if (act === 'tray') {
        stagingTray.add({
          id: `mat:${mat.id}`,
          kind: 'material',
          title: mat.title || mat.origin?.title || mat.id,
          subtitle: mat.type,
          ref: { materialId: mat.id, mtype: mat.type },
        });
        showToast('已放入创作篮', 'ok');
      } else if (act === 'draft' && mat.origin?.uri) void ctx.handleDraft(mat.origin.uri);
      else if (act === 'delete') void ctx.handleDelete(mid);
      return;
    }

    const vmodeBtn = target.closest<HTMLElement>('[data-m2-vmode]');
    if (vmodeBtn) {
      const vm = vmodeBtn.getAttribute('data-m2-vmode') as MaterialViewMode;
      ctx.store.setFilter({ viewMode: vm });
      ctx.syncUrlHash();
      if (vm === 'books') void ctx.loadList();
      return;
    }

    const topAct = target.closest<HTMLElement>('[data-m2-top]')?.getAttribute('data-m2-top');
    if (topAct) {
      if (topAct === 'toggle-rail') {
        const next = !ctx.getRailCollapsed();
        ctx.setRailCollapsed(next);
        ctx.gridEl.classList.toggle('is-rail-collapsed', next);
        ctx.vlist.refresh();
        return;
      }
      if (topAct === 'kbd') { ctx.kbdModalEl.hidden = false; return; }
      if (topAct === 'import-toggle') { ctx.importPopEl.hidden = !ctx.importPopEl.hidden; return; }
      ctx.importPopEl.hidden = true;
      if (topAct === 'upload') { ctx.fileInput.click(); return; }
      if (topAct === 'spark') {
        const sparkBtn = document.getElementById('btn-spark') || document.querySelector<HTMLElement>('[data-spark-open]');
        if (sparkBtn) sparkBtn.click();
        else showToast('按 Alt+N 或点击导航顶栏打开灵感速记', 'info');
        return;
      }
      if (topAct === 'video') {
        runMaterialVideoRegister({ api: ctx.api, loadFacets: ctx.loadFacets, loadList: ctx.loadList });
        return;
      }
      if (topAct === 'ingest') {
        const btn = target.closest<HTMLButtonElement>('[data-m2-top]');
        if (btn) btn.disabled = true;
        void ctx.api.triggerIngest()
          .then(async (res) => {
            showToast(res.job_id ? `采集任务已提交（${res.job_id}）` : '采集任务已提交', 'ok');
            await Promise.all([ctx.loadFacets(), ctx.loadList({ invalidate: true })]);
          })
          .catch((err: unknown) => showToast(`采集失败：${err instanceof Error ? err.message : String(err)}`, 'err'))
          .finally(() => { if (btn) btn.disabled = false; });
        return;
      }
    }

    const smBtn = target.closest<HTMLElement>('[data-m2-sm]');
    if (smBtn) {
      ctx.store.setFilter({ searchMode: smBtn.getAttribute('data-m2-sm') as MaterialSearchMode });
      if (ctx.store.getSnapshot().filter.query.trim()) void ctx.loadList();
      return;
    }

    const rmChip = target.closest<HTMLElement>('[data-m2-chip-rm]')?.getAttribute('data-m2-chip-rm');
    if (rmChip) {
      if (rmChip === 'all') ctx.store.resetFilters();
      else if (rmChip === 'domain') ctx.store.setFilter({ domain: '' });
      else if (rmChip === 'coll') ctx.store.setFilter({ coll: '' });
      else if (rmChip === 'src') ctx.store.setFilter({ src: '' });
      else if (rmChip === 'tag') ctx.store.setFilter({ tag: '' });
      else if (rmChip === 'type') ctx.store.setFilter({ type: '' });
      else if (rmChip === 'spark') ctx.store.setFilter({ spark: false });
      else if (rmChip === 'lowConf') ctx.store.setFilter({ lowConf: false });
      else if (rmChip === 'query') { ctx.searchEl.value = ''; ctx.store.setFilter({ query: '' }); }
      ctx.syncUrlHash();
      void ctx.loadList();
      return;
    }

    const railBtn = target.closest<HTMLElement>('[data-m2-rail]');
    if (railBtn) {
      const kind = railBtn.getAttribute('data-m2-rail');
      const val = railBtn.getAttribute('data-val') ?? '';
      if (kind === 'retry-facets') { void ctx.loadFacets(); return; }
      if (kind === 'more-src') { ctx.setShowAllSources(true); ctx.repaint(); return; }
      if (kind === 'more-tag') { ctx.setShowAllTags(true); ctx.repaint(); return; }
      if (kind === 'new-coll') {
        void ctx.loadMediaModals().then((mod) => {
          if (!ctx.isDestroyed()) mod.openNewCollectionModal(ctx.root, ctx.api, ctx.loadFacets);
        });
        return;
      }
      if (kind === 'all') {
        ctx.store.setFilter({ src: '', domain: '', tab: 'all', coll: '', tag: '', spark: false, lowConf: false });
      } else if (kind === 'tab') {
        ctx.store.setFilter({ tab: val as MaterialTab, domain: '', src: '', coll: '', tag: '', spark: false, lowConf: false });
      } else if (kind === 'domain') {
        const cur = ctx.store.getSnapshot().filter.domain;
        ctx.store.setFilter({ domain: (cur === val ? '' : val) as MaterialDomain, tab: cur === val ? 'inbox' : 'all' });
      } else if (kind === 'spark') {
        ctx.store.setFilter({ spark: !ctx.store.getSnapshot().filter.spark, lowConf: false, tab: 'all' });
      } else if (kind === 'lowconf') {
        ctx.store.setFilter({ lowConf: !ctx.store.getSnapshot().filter.lowConf, spark: false, tab: 'all' });
      } else if (kind === 'coll') {
        const cur = ctx.store.getSnapshot().filter.coll;
        ctx.store.setFilter({ coll: cur === val ? '' : val, tab: 'all' });
      } else if (kind === 'src') {
        const cur = ctx.store.getSnapshot().filter.src;
        ctx.store.setFilter({ src: cur === val ? '' : val, tab: 'all' });
      } else if (kind === 'tag') {
        const cur = ctx.store.getSnapshot().filter.tag;
        ctx.store.setFilter({ tag: cur === val ? '' : val, tab: 'all' });
      }
      ctx.syncUrlHash();
      void ctx.loadList();
      return;
    }

    const selAct = target.closest<HTMLElement>('[data-m2-sel]')?.getAttribute('data-m2-sel');
    if (selAct) {
      runMaterialSelectionAction(selAct, {
        root: ctx.root,
        api: ctx.api,
        store: ctx.store,
        isDestroyed: ctx.isDestroyed,
        loadMediaModals: ctx.loadMediaModals,
        loadFacets: ctx.loadFacets,
        loadList: ctx.loadList,
        handleTriage: ctx.handleTriage,
        isBatchDeleteArmed: ctx.isBatchDeleteArmed,
        setBatchDeleteArmed: ctx.setBatchDeleteArmed,
        repaint: ctx.repaint,
      });
      return;
    }

    if (target.closest('[data-m2-retry="list"]')) { void ctx.loadList({ invalidate: true }); return; }
    const emptyAct = target.closest<HTMLElement>('[data-m2-empty-act]')?.getAttribute('data-m2-empty-act');
    if (emptyAct === 'reset') {
      ctx.store.resetFilters();
      ctx.syncUrlHash();
      void ctx.loadList();
      return;
    }
    if (emptyAct === 'all') {
      ctx.store.setFilter({ tab: 'all' });
      ctx.syncUrlHash();
      void ctx.loadList();
      return;
    }

    const actEl = target.closest<HTMLElement>('[data-m2-act]');
    if (actEl) {
      const act = actEl.getAttribute('data-m2-act');
      if (act === 'toggle-book') {
        const bk = actEl.getAttribute('data-book') ?? '';
        if (bk) ctx.store.toggleBookExpanded(bk);
        return;
      }
      const mid = actEl.getAttribute('data-mid') ?? '';
      if (!mid) return;
      if (act === 'pick') {
        ctx.setBatchDeleteArmed(false);
        ctx.store.toggleSelected(mid);
      } else if (act === 'open' && (ev.metaKey || ev.ctrlKey)) {
        ev.preventDefault();
        ctx.store.toggleSelected(mid);
      } else if (act === 'open') {
        ctx.openDrawer(mid);
      } else if (act === 'star') {
        const m = ctx.store.findById(mid);
        if (m) void ctx.handleTriage(mid, { starred: !m.triage?.starred });
      } else if (act === 'read') {
        const m = ctx.store.findById(mid);
        if (m) void ctx.handleTriage(mid, { read: !m.triage?.read });
      } else if (act === 'lightbox') {
        void ctx.openLightbox(mid);
      } else if (act === 'more') {
        ctx.openContextMenu(actEl, mid);
      }
    }
  };
}

export function createMaterialKeydownHandler(ctx: MaterialEventsContext): (ev: KeyboardEvent) => void {
  return (ev: KeyboardEvent): void => {
    if (!ctx.isHostVisible(ctx.host) || ev.isComposing || ev.keyCode === 229) return;
    const t = ev.target as HTMLElement | null;
    const inEdit = Boolean(t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable));
    if (ev.key === '/' && !ev.metaKey && !ev.ctrlKey && !ev.altKey && !inEdit) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      ctx.searchEl.focus();
      ctx.searchEl.select();
      return;
    }
    if (ev.key === 'Escape') {
      if (!ctx.kbdModalEl.hidden) { ctx.kbdModalEl.hidden = true; return; }
      if (!ctx.menuEl.hidden) { ev.preventDefault(); ctx.closeContextMenu(); return; }
      if (!ctx.isLightboxOpen() && ctx.drawer.isOpen()) {
        ev.preventDefault();
        ctx.setWideFolio(false);
        ctx.gridEl.classList.remove('is-wide-folio');
        ctx.drawer.close();
        ctx.store.setDrawer('');
        ctx.syncUrlHash();
        return;
      }
      if (ctx.store.getSnapshot().selectedIds.length) { ctx.store.clearSelection(); }
      return;
    }
    if (inEdit) return;
    const snap = ctx.store.getSnapshot();
    const list = snap.items;
    if (!list.length) return;
    const curIdx = Math.max(0, list.findIndex((m) => m.id === (snap.focusId || snap.drawerId)));
    const keyLow = ev.key.toLowerCase();
    if (keyLow === 'j' || ev.key === 'ArrowDown') {
      ev.preventDefault();
      const nextIdx = Math.min(list.length - 1, curIdx + 1);
      ctx.store.setFocus(list[nextIdx].id);
      ctx.vlist.scrollToIndex(nextIdx);
    } else if (keyLow === 'k' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const prevIdx = Math.max(0, curIdx - 1);
      ctx.store.setFocus(list[prevIdx].id);
      ctx.vlist.scrollToIndex(prevIdx);
    } else if ((ev.key === ' ' || ev.key === 'Enter') && list[curIdx]) {
      ev.preventDefault();
      if (snap.drawerId === list[curIdx].id) {
        ctx.drawer.close();
        ctx.store.setDrawer('');
        ctx.syncUrlHash();
      } else {
        ctx.openDrawer(list[curIdx].id);
      }
    } else if (keyLow === 'x' && list[curIdx]) {
      ctx.store.toggleSelected(list[curIdx].id);
    } else if (keyLow === 's' && list[curIdx]) {
      void ctx.handleTriage(list[curIdx].id, { starred: !list[curIdx].triage?.starred });
    } else if (keyLow === 'e' && list[curIdx]) {
      void ctx.handleTriage(list[curIdx].id, { read: !list[curIdx].triage?.read });
    } else if (keyLow === 'b' && list[curIdx]) {
      const m = list[curIdx];
      stagingTray.add({ id: `mat:${m.id}`, kind: 'material', title: m.title || m.id, subtitle: m.type, ref: { materialId: m.id, mtype: m.type } });
      showToast('已放入创作篮', 'ok');
    } else if (keyLow === 'w' && ctx.drawer.isOpen()) {
      const next = !ctx.getWideFolio();
      ctx.setWideFolio(next);
      ctx.gridEl.classList.toggle('is-wide-folio', next);
    } else if (ev.key === '[') {
      const next = !ctx.getRailCollapsed();
      ctx.setRailCollapsed(next);
      ctx.gridEl.classList.toggle('is-rail-collapsed', next);
      ctx.vlist.refresh();
    }
  };
}
