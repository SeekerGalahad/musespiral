/**
 * `#book` 现代 TS 视图入口（ENG-03 Slice 4，替代 ui_src/views/book.js）。
 *
 * 幂等挂载：首次调用注入 `BOOK_VIEW_HTML`、重跑图标装配、绑定写作台/抽屉/
 * `hashchange` 离开自动保存监听，并登记 `window.VAPI.book = { enter }`。
 */
import './book.css';
import { BOOK_VIEW_HTML } from './template';
import {
  BookRoute,
  bkHosts,
  bkMsg,
  bkOnRoute,
  bkParseRoute,
  bkState,
  bkWin,
  elById,
  onBtn,
} from './pure';
import { bkDlgCompile } from './dialog_compile';
import { bkLoadShelf } from './shelf';

let mounted = false;

function bkDeskSkeleton(): void {
  const w = bkWin();
  const t = elById('bk-tree');
  if (t) {
    t.innerHTML =
      '<div class="bk-tree-head"><div class="skel"><div class="skel-line w70"></div><div class="skel-line w90"></div></div></div>' +
      '<div class="bk-tree-scroll">' +
      w.skelRows(6) +
      '</div>';
  }
  const e = elById('bk-editor');
  if (e) {
    e.innerHTML =
      '<div style="flex:1;margin:var(--space-md);border-radius:var(--radius-btn);background:var(--paper-2)" aria-hidden="true"></div>';
  }
  const p = elById('bk-panel');
  if (p) p.innerHTML = '<div style="padding:var(--space-md)">' + w.skelRows(3) + '</div>';
}

export function bkSyncPanels(): void {
  const body = elById('bk-desk-body');
  const panel = elById('bk-panel');
  const tg = elById('bk-panel-toggle');
  if (!body || !panel) return;
  const drawer = typeof window.matchMedia === 'function' && matchMedia('(max-width:1120px)').matches;
  const open = body.classList.contains('bk-panel-open');
  if (drawer) {
    panel.classList.toggle('bk-open', open);
    panel.classList.remove('bk-collapsed');
    if (open) panel.removeAttribute('inert');
    else panel.setAttribute('inert', '');
    tg?.setAttribute('aria-pressed', open ? 'true' : 'false');
  } else {
    panel.classList.remove('bk-open');
    const off = body.classList.contains('bk-panel-off');
    panel.classList.toggle('bk-collapsed', off);
    if (off) panel.setAttribute('inert', '');
    else panel.removeAttribute('inert');
  }
  if (tg) tg.hidden = !drawer;
}

async function bkEnterDesk(r: BookRoute): Promise<void> {
  const w = bkWin();
  const st = bkState();
  st.slug = r.slug;
  st.route = r;
  const sh = elById('bk-shelf');
  const dk = elById('bk-desk');
  const cb = elById('bk-compile-btn');
  const cr = elById('bk-crumb');
  if (sh) sh.hidden = true;
  if (dk) dk.hidden = false;
  if (cb) cb.hidden = false;
  if (cr) cr.innerHTML = '';
  bkDeskSkeleton();
  bkSyncPanels();
  const d = w.__msDist;
  if (!d || !d.loadBookDesk) {
    bkMsg('写作台模块尚未就绪（前端产物未构建）', 'err', {
      label: '重试',
      run: () => void bkEnterDesk(r),
    });
    return;
  }
  d.loadBookDesk()
    .then((mod) =>
      mod.mountBookDesk({
        route: { slug: r.slug, node: r.node || undefined, scene: r.scene || undefined, tab: r.tab || 'scene' },
        hosts: bkHosts(),
        onRoute: bkOnRoute,
        msg: bkMsg,
      }),
    )
    .then((h) => {
      if (st.slug !== r.slug) {
        h.destroy();
        return;
      }
      st.handle = h;
      st.slugFor = r.slug;
    })
    .catch((err) => {
      if (window.console && console.error) console.error('loadBookDesk:', err);
      bkMsg('写作台模块装载失败（' + ((err && err.message) || err) + '）', 'err', {
        label: '重试',
        run: () => void bkEnterDesk(r),
      });
    });
}

function bkFlushOnHash(): void {
  const w = bkWin();
  const st = bkState();
  const info = w.routeInfo();
  const leaving = info.name !== 'book';
  const slugNow = info.name === 'book' ? info.params.get('slug') || '' : '';
  const slugChanged = !!(st.slug && slugNow && slugNow !== st.slug);
  if (!(leaving || slugChanged)) return;
  const h = st.handle;
  st.handle = null;
  if (h) {
    void h.flushSave().then((ok) => {
      h.destroy();
      if (!ok) w.toast('这一章的修改已存为草稿，回到该章可恢复', w.WN);
    });
  }
  if (leaving) st.slug = '';
}

function bkBindOnce(): void {
  const st = bkState();
  if (st.bound) return;
  st.bound = true;
  onBtn('bk-back', () => {
    location.hash = '#book';
  });
  onBtn('bk-compile-btn', () => {
    void bkDlgCompile();
  });
  onBtn('bk-tree-toggle', () => {
    const b = elById('bk-desk-body');
    if (!b) return;
    st.zen = false;
    elById('bk-zen-toggle')?.setAttribute('aria-pressed', 'false');
    b.classList.toggle('bk-tree-off');
    const off = b.classList.contains('bk-tree-off');
    elById('bk-tree-toggle')?.setAttribute('aria-pressed', off ? 'true' : 'false');
    const col = elById('bk-tree');
    if (off) col?.setAttribute('inert', '');
    else col?.removeAttribute('inert');
  });
  if (elById('bk-aside-toggle')) {
    onBtn('bk-aside-toggle', () => {
      const b = elById('bk-desk-body');
      if (!b) return;
      st.zen = false;
      elById('bk-zen-toggle')?.setAttribute('aria-pressed', 'false');
      b.classList.toggle('bk-panel-off');
      const off = b.classList.contains('bk-panel-off');
      elById('bk-aside-toggle')?.setAttribute('aria-pressed', off ? 'true' : 'false');
      bkSyncPanels();
    });
  }
  if (elById('bk-zen-toggle')) {
    onBtn('bk-zen-toggle', () => {
      const b = elById('bk-desk-body');
      if (!b) return;
      st.zen = !st.zen;
      if (st.zen) {
        st.preZenTree = b.classList.contains('bk-tree-off');
        st.preZenPanel = b.classList.contains('bk-panel-off');
        b.classList.add('bk-tree-off');
        b.classList.add('bk-panel-off');
        b.classList.remove('bk-panel-open');
      } else {
        b.classList.toggle('bk-tree-off', st.preZenTree);
        b.classList.toggle('bk-panel-off', st.preZenPanel);
      }
      const tOff = b.classList.contains('bk-tree-off');
      const pOff = b.classList.contains('bk-panel-off');
      elById('bk-zen-toggle')?.setAttribute('aria-pressed', st.zen ? 'true' : 'false');
      elById('bk-tree-toggle')?.setAttribute('aria-pressed', tOff ? 'true' : 'false');
      elById('bk-aside-toggle')?.setAttribute('aria-pressed', pOff ? 'true' : 'false');
      const col = elById('bk-tree');
      if (tOff) col?.setAttribute('inert', '');
      else col?.removeAttribute('inert');
      bkSyncPanels();
    });
  }
  onBtn('bk-panel-toggle', () => {
    const b = elById('bk-desk-body');
    if (!b) return;
    b.classList.toggle('bk-panel-open');
    bkSyncPanels();
  });
  if (typeof window.matchMedia === 'function') {
    const mq = matchMedia('(max-width:1120px)');
    const l = () => bkSyncPanels();
    if (mq.addEventListener) mq.addEventListener('change', l);
    else mq.addListener(l);
  }
  window.addEventListener('hashchange', bkFlushOnHash);
}

async function enterBook(): Promise<void> {
  const w = bkWin();
  const st = bkState();
  bkBindOnce();
  const route = w.routeInfo();
  const r = bkParseRoute(route.params);
  if (!r) {
    st.slug = '';
    st.route = null;
    const desk = elById('bk-desk');
    if (desk) desk.hidden = true;
    const cb = elById('bk-compile-btn');
    if (cb) cb.hidden = true;
    const sh = elById('bk-shelf');
    if (sh) sh.hidden = false;
    await bkLoadShelf(false);
    return;
  }
  await bkEnterDesk(r);
}

export function mountBookView(): void {
  const host = elById('view-book');
  if (!host) return;
  const w = bkWin();
  if (!mounted) {
    host.innerHTML = BOOK_VIEW_HTML;
    w.mountChrome?.();
    if (!w.VAPI) w.VAPI = {};
    w.VAPI.book = { enter: enterBook };
    bkBindOnce();
    mounted = true;
  }
  void enterBook();
}
