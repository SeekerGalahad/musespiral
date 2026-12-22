/**
 * `#article` 编辑器、实时预览同步滚动与保存模块（ENG-03 Slice 3）。
 */
import {
  EDLH,
  EDPT,
  LIVE_CSS,
  LIVE_CSS_DARK,
  PVS,
  ST4,
  artWin,
  elById,
  getApplySession,
  mdBlocks,
} from './pure';
import { loadAnnotations, maybeBubble, syncGutter } from './editor_annot';

let liveTimer: ReturnType<typeof setTimeout> | null = null;
let bubbleTimer: ReturnType<typeof setTimeout> | null = null;
let sLock = false;
const sEcho = { p: -1, e: -1 };

export function renderLive(): void {
  const w = artWin();
  if (!w.LF || !w.EA) return;
  w.LF.srcdoc = `<!DOCTYPE html><meta charset="utf-8"><style>${LIVE_CSS}${w.themeDark() ? LIVE_CSS_DARK : ''}</style>${w.mdToHtml(w.EA.value, w.dirOf(w.state.detailPath))}`;
}

export function scheduleLive(): void {
  if (liveTimer) clearTimeout(liveTimer);
  liveTimer = setTimeout(renderLive, 300);
}

export function syncPreview(): void {
  const w = artWin();
  if (!w.LF || !w.EA) return;
  try {
    const d = w.LF.contentDocument;
    if (!d || !d.body) return;
    const bs = mdBlocks(w.EA.value, w.BANCHOR, w.MVID_OPEN);
    const els = d.querySelectorAll<HTMLElement>(PVS);
    if (!bs.length || !els.length) return;
    const lf = Math.max(0, (w.EA.scrollTop - EDPT) / EDLH);
    let bi = bs.length - 1;
    let fr = 0;
    for (let i = 0; i < bs.length; i++) {
      const sp = bs[i];
      const n = sp[1] - sp[0];
      if (lf < sp[1] || i === bs.length - 1) {
        bi = i;
        fr = n ? Math.min(1, Math.max(0, (lf - sp[0]) / n)) : 0;
        break;
      }
    }
    const el = els[Math.min(bi, els.length - 1)];
    const b = d.documentElement;
    sLock = true;
    const t = Math.max(0, el.offsetTop + fr * Math.max(0, el.offsetHeight - 6));
    b.scrollTop = t;
    sEcho.p = t;
    setTimeout(() => { sLock = false; }, 0);
  } catch {
    // ignore cross-frame race
  }
}

export function bindLiveFrameScroll(): void {
  const w = artWin();
  if (!w.LF) return;
  w.LF.onload = () => {
    const d = w.LF?.contentDocument;
    if (!d) return;
    d.addEventListener('scroll', () => {
      if (sLock || !w.EA) return;
      const b = d.documentElement;
      if (sEcho.p >= 0) {
        const sw = Math.abs(b.scrollTop - sEcho.p) < 2;
        sEcho.p = -1;
        if (sw) return;
      }
      const bs = mdBlocks(w.EA.value, w.BANCHOR, w.MVID_OPEN);
      const els = d.querySelectorAll<HTMLElement>(PVS);
      if (!bs.length || !els.length) return;
      const y = b.scrollTop;
      let bi = els.length - 1;
      let fr = 0;
      for (let i = 0; i < els.length; i++) {
        const el = els[i];
        const h = el.offsetHeight;
        if (y < el.offsetTop + h || i === els.length - 1) {
          bi = i;
          fr = h ? Math.min(1, Math.max(0, (y - el.offsetTop) / h)) : 0;
          break;
        }
      }
      const sp = bs[Math.min(bi, bs.length - 1)];
      const n = sp[1] - sp[0];
      sLock = true;
      const t = Math.max(0, (sp[0] + (n ? fr * n : 0)) * EDLH + EDPT);
      w.EA.scrollTop = t;
      sEcho.e = t;
      setTimeout(() => { sLock = false; }, 0);
    });
  };
}

export function setSaveSt(st: string, why?: string): void {
  const w = artWin();
  w.state.saveSt = st;
  if (st === 'failed') w.state.saveErr = why || w.state.saveErr || '未知错误';
  const m = ST4[st] || ST4.saved;
  const el = elById('ed-saved');
  if (!el) return;
  el.className = `badge ${m.c}`;
  el.textContent = (st === 'saved' && w.state.savedAt) ? `${m.t} ${w.state.savedAt}` : m.t;
  el.title = st === 'failed' ? w.state.saveErr : (st === 'dirty' ? '⌘S / Ctrl+S 保存' : '');
}

export function updateStatusbar(): void {
  const w = artWin();
  const charsEl = elById('ed-chars');
  if (charsEl && w.EA) charsEl.textContent = String(w.EA.value.replace(/\s+/g, '').length);
  setSaveSt(w.state.saveSt || 'saved');
  const aiEl = elById('ed-ai');
  if (aiEl) aiEl.textContent = w.state.aiModel || '未配置';
}

export async function mountEdit(): Promise<void> {
  const w = artWin();
  const p = w.state.detailPath;
  if (!p || !w.EA) return;
  if (w.state.editPath !== p || !w.state.editLoaded) {
    try {
      const b = await w.getJSON(`/api/article/body?path=${encodeURIComponent(p)}`);
      w.EA.value = b.content || '';
      w.state.editPath = p;
      w.state.editLoaded = true;
      w.state.savedAt = '';
      w.state.saveSt = 'saved';
      w.state.saveErr = '';
    } catch (err: any) {
      w.toast(`载入正文失败：${err.message}`, 'error');
      return;
    }
  }
  if (w.__mdpubEditor) {
    w.__mdpubEditor.article = p;
    w.__mdpubEditor.activate?.(w.EA);
  } else if (!w.state._edq) {
    w.state._edq = 1;
    const es = document.createElement('script');
    es.src = 'assets/editor.js';
    es.onload = () => {
      if (w.__mdpubEditor && w.EA) {
        w.__mdpubEditor.article = p;
        w.__mdpubEditor.activate?.(w.EA);
      }
    };
    document.head.appendChild(es);
  }
  if (w.__msDist?.workbench) w.__msDist.workbench.openArticle(p, w.EA.value || '');
  if (w.state.aiModel === null) {
    w.getJSON('/api/health')
      .then((h) => { w.state.aiModel = (h && h.ai && h.ai.model) || ''; updateStatusbar(); })
      .catch(() => { w.state.aiModel = ''; updateStatusbar(); });
  }
  syncGutter();
  w.renderHl();
  renderLive();
  updateStatusbar();
  const as = getApplySession();
  if (as.wbOutline) as.wbOutline();
  await loadAnnotations();
}

export async function handleSaveBody(): Promise<void> {
  const w = artWin();
  const p = w.state.detailPath;
  if (!p || !w.EA || !w.ES) return;
  const ok = await w.askConfirm({
    title: '保存正文',
    message: `仅替换「${w.detailTitle(p)}」的正文（frontmatter 不动）；旧版留 .md.bak。`,
    confirmText: '保存',
  });
  if (!ok) return;
  w.ES.disabled = true;
  setSaveSt('saving');
  try {
    await w.postJSON('/api/article/save', { article: p, content: w.EA.value, confirm: true });
    const t = new Date();
    w.state.savedAt = `${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}`;
    setSaveSt('saved');
    w.toast('正文已保存（旧版在 .md.bak）', 'success');
    await w.refreshArticleState();
  } catch (err: any) {
    setSaveSt('failed', err.message);
    w.toast(`保存失败：${err.message}`, 'error');
  } finally {
    w.ES.disabled = false;
  }
}

export function toggleCm6(): void {
  const w = artWin();
  const host = elById('ed-cm6-host');
  const btn = elById('ed-cm6-btn');
  const d = w.__msDist;
  if (!host || !d || !d.workbench || !w.EA) {
    w.toast('现代编辑器尚未就绪', 'warning');
    return;
  }
  const cm5 = document.querySelector<HTMLElement>('.ed-stack .CodeMirror');
  if (!host.hidden) {
    const sh = d.workbench.getShell();
    if (sh) {
      w.EA.value = sh.getValue();
      if (w.__mdpubEditor?.cm) w.__mdpubEditor.cm.setValue(w.EA.value);
    }
    host.hidden = true;
    if (cm5) cm5.style.display = '';
    btn?.classList.remove('is-active');
    return;
  }
  d.workbench.mount(host, w.EA.value || '', {
    outlineEl: elById('wb-left-outline'),
    charCountEl: elById('ed-chars'),
    savedEl: elById('ed-saved'),
  }).then((sh: any) => {
    d.workbench!.openArticle(w.state.detailPath || '', w.EA!.value || '');
    host.hidden = false;
    if (cm5) cm5.style.display = 'none';
    btn?.classList.add('is-active');
    sh.onChange?.((t: string) => {
      if (w.EA) w.EA.value = t;
      w.state.saveSt = 'dirty';
      scheduleLive();
      updateStatusbar();
    });
  }).catch((e: any) => w.toast(`CM6 加载失败：${e.message}`, 'error'));
}

export function bindEditorAreaEvents(): void {
  const w = artWin();
  if (!w.EA) return;
  w.EA.addEventListener('input', () => {
    w.state.saveSt = 'dirty';
    syncGutter();
    w.renderHl();
    scheduleLive();
    updateStatusbar();
    w.hideBubble();
  });
  w.EA.addEventListener('scroll', () => {
    if (!w.EA) return;
    if (w.EG) w.EG.scrollTop = w.EA.scrollTop;
    if (w.HL) {
      w.HL.scrollTop = w.EA.scrollTop;
      w.HL.scrollLeft = w.EA.scrollLeft;
    }
    if (!w.state.bubAt || Date.now() - w.state.bubAt > 300) w.hideBubble();
    if (sEcho.e >= 0) {
      const sw = Math.abs(w.EA.scrollTop - sEcho.e) < 2;
      sEcho.e = -1;
      if (sw) return;
    }
    syncPreview();
  });
  w.EA.addEventListener('mouseup', maybeBubble);
  w.EA.addEventListener('keyup', (e) => {
    if (e.shiftKey || e.key.indexOf('Arrow') === 0) {
      if (bubbleTimer) clearTimeout(bubbleTimer);
      bubbleTimer = setTimeout(() => { bubbleTimer = null; maybeBubble(); }, 300);
    }
  });
}
