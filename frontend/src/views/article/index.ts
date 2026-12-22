/**
 * `#article` 现代 TS 视图入口（ENG-03 Slice 3，替代 ui_src/views/article.js）。
 *
 * 幂等挂载：首次调用注入 `ARTICLE_VIEW_HTML`、回填 core 全局引用、重跑图标/独立脚本
 * boot、绑定 DOM/快捷键/脏守卫，并登记 `window.VAPI.article`；后续路由切换仅执行 `enterArticle`。
 */
import './article.css';
import { ARTICLE_VIEW_HTML } from './template';
import { VALID_TABS, artWin, elById, getApplySession } from './pure';
import {
  bindEditorAreaEvents,
  bindLiveFrameScroll,
  handleSaveBody,
  renderLive,
  toggleCm6,
} from './editor';
import {
  handleAnnotateAI,
  handleAnnotateDel,
  submitAnnot,
  toggleAnnotate,
} from './editor_annot';
import { pRun, renderDetail, setTab } from './panels';
import {
  artApply,
  handleQualityLoop,
  handleTitleAB,
  handleTitleApply,
  openViewer,
} from './panels_ops';

let mounted = false;

function cpMain(): void {
  const w = artWin();
  if (w.state.tab === 'edit') void handleSaveBody();
  else if (w.state.tab === 'variants') void w.handleBatch(elById('variants-batch-btn'));
  else if (w.state.tab === 'actions') void w.handlePublish(w.PB);
  else w.toast('当前 Tab 无主操作（⌘⏎ 适用于编辑/变体/操作）', 'error');
}

function bindArticle(): void {
  const w = artWin();
  const as = getApplySession();
  as.sel = () => {
    try {
      return w.EA ? w.EA.value.slice(w.EA.selectionStart, w.EA.selectionEnd).trim() : '';
    } catch {
      return '';
    }
  };
  elById('detail-tabs')?.addEventListener('click', (event) => {
    const tab = (event.target as Element | null)?.closest('[data-tab]');
    if (!tab) return;
    setTab(tab.getAttribute('data-tab') || 'edit', true);
  });
  elById('adapt-buttons')?.addEventListener('click', (event) => {
    const button = (event.target as Element | null)?.closest<HTMLElement>('[data-adapt]');
    if (!button) return;
    void w.handleAdapt(button.getAttribute('data-adapt') || '', button);
  });
  elById('variant-grid')?.addEventListener('click', (event) => {
    const target = event.target as Element | null;
    const view = target?.closest('[data-vview]');
    if (view) { openViewer(view.getAttribute('data-vview') || ''); return; }
    const adapt = target?.closest<HTMLElement>('[data-vadapt]');
    if (adapt) { void w.handleAdapt(adapt.getAttribute('data-vadapt') || '', adapt); return; }
    const pack = target?.closest<HTMLElement>('[data-vpack]');
    if (pack) {
      void w.handlePack(pack.getAttribute('data-vpack') || '', pack.getAttribute('data-vrel') || null, pack);
    }
  });
  elById('variants-batch-btn')?.addEventListener('click', () => {
    void w.handleBatch(elById('variants-batch-btn'));
  });
  elById('pack-btn')?.addEventListener('click', () => {
    const plat = elById<HTMLSelectElement>('pack-platform')?.value || '';
    const v = elById<HTMLSelectElement>('pack-variant')?.value || null;
    void w.handlePack(plat, v, elById('pack-btn'));
  });
  w.PB?.addEventListener('click', () => { void w.handlePublish(w.PB); });
  elById('batch-btn')?.addEventListener('click', () => { void w.handleBatch(elById('batch-btn')); });
  const pipeBtn = elById('pipe-run');
  if (pipeBtn) pipeBtn.onclick = pRun;
  elById('ql-btn')?.addEventListener('click', () => {
    const b = elById<HTMLButtonElement>('ql-btn');
    if (b) void handleQualityLoop(b);
  });
  elById('ab-btn')?.addEventListener('click', () => {
    const b = elById<HTMLButtonElement>('ab-btn');
    if (b) void handleTitleAB(b);
  });
  elById('ab-result')?.addEventListener('click', (event) => {
    const b = (event.target as Element | null)?.closest<HTMLButtonElement>('[data-ab-apply]');
    if (b) void handleTitleApply(b.getAttribute('data-ab-apply') || '', b, renderDetail);
  });
  elById('mark-reviewed-btn')?.addEventListener('click', () => { void w.handleMarkReviewed(); });
  w.ES?.addEventListener('click', () => { void handleSaveBody(); });
  elById('ed-cm6-btn')?.addEventListener('click', toggleCm6);
  elById('edit-annotate-toggle')?.addEventListener('click', toggleAnnotate);
  w.AA?.addEventListener('click', () => { void handleAnnotateAI(artApply); });
  elById('annot-list')?.addEventListener('click', (event) => {
    const target = event.target as Element | null;
    const b = target?.closest('[data-annot-del]');
    if (b) void handleAnnotateDel(b.getAttribute('data-annot-del') || '');
    if (target?.closest('[data-annot-ai]')) void handleAnnotateAI(artApply);
  });
  elById('annot-ok')?.addEventListener('click', submitAnnot);
  elById('annot-cancel')?.addEventListener('click', () => w.hideBubble());
  elById('annot-input')?.addEventListener('keydown', (e) => {
    if (e.isComposing || (e as KeyboardEvent).keyCode === 229) return;
    if (e.key === 'Enter') { e.preventDefault(); submitAnnot(); }
    if (e.key === 'Escape') w.hideBubble();
  });
  elById('viewer-close')?.addEventListener('click', () => w.closeDlg('viewer'));
  bindLiveFrameScroll();
  bindEditorAreaEvents();
  document.addEventListener('keydown', (e) => {
    if (e.isComposing || e.keyCode === 229 || e.defaultPrevented) return;
    const section = elById('view-article');
    if (!section || section.hidden) return;
    if ((e.metaKey || e.ctrlKey) && (e.key === 's' || e.key === 'S') && !e.shiftKey) {
      e.preventDefault();
      void handleSaveBody();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      cpMain();
    }
  });
  w.__ms?.dirty?.register('article:editor', {
    category: 'editor',
    label: '文章正文未保存',
    isDirty: () => !!(w.state.editLoaded && (w.state.saveSt === 'dirty' || w.state.saveSt === 'saving')),
    flush: () => w.__ms?.drafts?.flushSync?.('article'),
  });
}

async function enterArticle(): Promise<void> {
  const w = artWin();
  const raw = (location.hash || '').replace(/^#/, '');
  const at = raw.indexOf('?');
  const params = new URLSearchParams(at >= 0 ? raw.slice(at + 1) : '');
  const path = params.get('path') || '';
  const tab = params.get('tab') || 'edit';
  w.state.tab = VALID_TABS.indexOf(tab) >= 0 ? tab : 'edit';
  if (tab === 'diff') w.state.tab = 'diff';
  if (!path) {
    location.hash = '#publish';
    return;
  }
  await Promise.all([w.loadArticles(), w.loadPlatforms()]);
  await w.loadDetail(path);
  renderDetail();
  if (w.state.pendAct) {
    const act = w.state.pendAct;
    w.state.pendAct = '';
    w.cpFire(act);
  }
}

export function mountArticleView(): void {
  const host = elById('view-article');
  if (!host) return;
  const w = artWin();
  if (!mounted) {
    host.innerHTML = ARTICLE_VIEW_HTML;
    w.mountChrome?.();
    w.bindEditorRefs?.();
    w.__mdpubTts?.boot?.();
    w.__mdpubVersions?.boot?.();
    if (!w.VAPI) w.VAPI = {};
    w.VAPI.article = {
      enter: enterArticle,
      repaint: renderDetail,
      setTab,
      live: renderLive,
    };
    bindArticle();
    mounted = true;
  }
  void enterArticle();
}
