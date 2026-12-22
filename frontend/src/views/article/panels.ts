/**
 * `#article` 右栏检视器核心面板（Tab 切换、预览、检查、对照、操作与详情渲染）。
 */
import {
  RENDER_RE,
  artWin,
  elById,
  fixCmd,
  getApplySession,
  pubGaps,
} from './pure';
import { mountEdit, renderLive, scheduleLive, updateStatusbar } from './editor';
import { artChrome, renderVariants } from './panels_ops';

let wbSyncing = 0;
let wbRightTab = 'preview';
let edPanelUnsub: (() => void) | null = null;
let mmPanelUnsub: (() => void) | null = null;

export function setTab(tab: string, updateHash: boolean): void {
  const w = artWin();
  w.state.tab = tab;
  const isRight = tab !== 'edit';
  if (isRight) wbRightTab = tab;
  const ar = wbRightTab || 'preview';
  document.querySelectorAll<HTMLElement>('#detail-tabs [data-tab]').forEach((el) => {
    const on = el.getAttribute('data-tab') === (isRight ? ar : 'edit');
    el.classList.toggle('is-active', on);
    el.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll<HTMLElement>('#wb-rbody [data-panel]').forEach((el) => {
    el.hidden = el.getAttribute('data-panel') !== ar;
  });
  const pe = elById('panel-edit');
  if (pe) pe.hidden = false;
  const as = getApplySession();
  if (as.wbSync) as.wbSync(tab);
  if (updateHash && w.state.detailPath && !wbSyncing) {
    wbSyncing = 1;
    location.hash = `#article?path=${encodeURIComponent(w.state.detailPath)}&tab=${tab}`;
    setTimeout(() => { wbSyncing = 0; }, 0);
  }
  if (tab === 'preview') mountPreview();
  if (tab === 'review') mountReview();
  if (tab === 'actions') renderActions(w.state.detailPath);
  if (tab === 'edit') void mountEdit();
  if (tab === 'variants') void renderVariants();
  if (tab === 'editorial') mountEditorialTab();
  if (tab === 'multimodal') mountMultimodalTab();
}

export function mountEditorialTab(): void {
  const w = artWin();
  const h = elById('panel-editorial');
  const p = w.state.detailPath;
  const d = w.__msDist;
  if (!h || !p || !d?.loadMultimodalPanel) return;
  if (edPanelUnsub) { edPanelUnsub(); edPanelUnsub = null; }
  d.loadMultimodalPanel().then((m) => {
    if (w.state.detailPath !== p) return;
    edPanelUnsub = m.mountEditorialPanel(h, p, {
      onJumpLine: (ln: number) => {
        setTab('edit', false);
        if (w.__mdpubEditor?.cm) w.__mdpubEditor.cm.setCursor({ line: Math.max(0, ln - 1), ch: 0 });
      },
      onApplyAnnotation: (ann: any) => (
        d.workbench
          ? d.workbench.applyAnnotationSuggestion(ann).then((ok) => {
            if (!ok || !w.EA) return;
            const b = d.workbench!.lastSyncedBody;
            if (b) {
              const s = getApplySession()._session;
              if (s) s.internalWrite = true;
              try {
                w.EA.value = b;
                if (w.__mdpubEditor?.cm) {
                  if (w.__mdpubEditor.activate) w.__mdpubEditor.activate(w.EA);
                  else w.__mdpubEditor.cm.setValue(b);
                }
              } finally {
                if (s) s.internalWrite = false;
              }
              w.state.saveSt = 'saved';
              w.renderHl();
              scheduleLive();
              updateStatusbar();
            }
          })
          : Promise.resolve()
      ),
    });
  }).catch((e: any) => w.toast(`编审面板加载失败：${e.message}`, 'error'));
}

export function mountMultimodalTab(): void {
  const w = artWin();
  const h = elById('panel-multimodal');
  const p = w.state.detailPath;
  const d = w.__msDist;
  if (!h || !p || !d?.loadMultimodalPanel) return;
  if (mmPanelUnsub) { mmPanelUnsub(); mmPanelUnsub = null; }
  d.loadMultimodalPanel().then((m) => {
    if (w.state.detailPath !== p) return;
    mmPanelUnsub = m.mountMultimodalPanel(h, p);
  }).catch((e: any) => w.toast(`多模态面板加载失败：${e.message}`, 'error'));
}

export function mountPreview(): void {
  const w = artWin();
  const detail = w.state.detail || {};
  const stage = elById('preview-stage');
  const empty = elById('preview-empty');
  const frame = elById<HTMLIFrameElement>('preview-frame');
  if (!stage || !empty || !frame) return;
  if (detail.renderable === false) {
    stage.hidden = true;
    empty.hidden = false;
    frame.removeAttribute('src');
    return;
  }
  stage.hidden = false;
  empty.hidden = true;
  const src = w.htmlPath(w.state.detailPath);
  if (frame.getAttribute('src') !== src) frame.src = src;
}

export function mountReview(): void {
  const w = artWin();
  const detail = w.state.detail || {};
  const stage = elById('review-stage');
  const empty = elById('review-empty');
  if (!stage || !empty) return;
  if (!detail.note) {
    stage.hidden = true;
    empty.hidden = false;
    return;
  }
  stage.hidden = false;
  empty.hidden = true;
  let frame = elById<HTMLIFrameElement>('review-frame');
  if (!frame) {
    frame = document.createElement('iframe');
    frame.id = 'review-frame';
    frame.className = 'review-frame';
    frame.title = '对照审阅';
    stage.appendChild(frame);
  }
  const src = w.reviewPath(w.state.detailPath, detail.note);
  if (frame.getAttribute('src') !== src) frame.src = src;
}

export function renderChecks(detail: Record<string, any>): void {
  const w = artWin();
  const checks: Array<any> = Array.isArray(detail.checks) ? detail.checks : [];
  const counts: Record<string, number> = { PASS: 0, WARN: 0, FAIL: 0 };
  checks.forEach((x) => {
    const l = x && (x.level || x[0]);
    if (counts[l] != null) counts[l] += 1;
  });
  const msgs = (l: string) => checks
    .filter((x) => (x.level || x[0]) === l)
    .map((x) => String((x.message != null ? x.message : x[1]) || ''))
    .join('；');
  const wt = counts.WARN ? ` title="${w.esc(msgs('WARN'))}"` : '';
  const ft = counts.FAIL ? ` title="${w.esc(msgs('FAIL'))}"` : '';
  const sumEl = elById('check-summary');
  if (sumEl) {
    sumEl.innerHTML = `<span class="badge pass">PASS ${counts.PASS}</span><span class="badge warn"${wt}>WARN ${counts.WARN}</span><span class="badge fail"${ft}>FAIL ${counts.FAIL}</span>`;
  }
  const row = (x: any) => {
    const raw = x && (x.level || x[0]);
    const l = counts[raw] != null ? raw : 'PASS';
    const lo = l.toLowerCase();
    const m = String((x && x.message != null ? x.message : x[1]) || '');
    return `<div class="check-row ${lo}"><span class="badge ${lo}">${w.esc(l)}</span><span class="check-msg">${w.esc(m)}${l === 'PASS' ? '' : `<code class="fix-cmd">$ ${fixCmd(m)}</code>`}</span></div>`;
  };
  const grp = (label: string, items: Array<any> | null, body?: string) => {
    if (!(items && items.length) && !body) return '';
    const open = items && items.some((x) => (x.level || x[0]) === 'FAIL') ? ' open' : '';
    return `<details class="action-group"${open}><summary style="cursor:pointer;font-weight:600">${label}</summary>${items ? items.map(row).join('') : body}</details>`;
  };
  const g: { format: Array<any>; render: Array<any> } = { format: [], render: [] };
  for (let i = 0; i < checks.length; i++) {
    g[RENDER_RE.test(String(checks[i].message || '')) ? 'render' : 'format'].push(checks[i]);
  }
  const note = (w.state.detail && w.state.detail.note) || '';
  const fc = `<div class="check-row"><span class="badge queued">CLI</span><span class="check-msg">AI 事实自检不在 check 门内（只标记不否决）：列出无原笔记依据的增量事实。<code class="fix-cmd">$ musespiral ai check-facts <文章> --note ${note ? w.esc(note) : '&lt;原笔记&gt;'}</code></span></div>`;
  const listEl = elById('check-list');
  if (listEl) {
    listEl.innerHTML = checks.length ? grp('格式检查', g.format) + grp('渲染检查', g.render) + grp('事实自检', null, fc) : '<div class="check-empty">无检查项</div>';
  }
}

export function renderActions(path: string): void {
  const w = artWin();
  const platforms: Array<any> = w.state.platforms || [];
  const manual = platforms.filter((p) => p.route === 'manual_pack');
  const official = platforms.filter((p) => p.route === 'official_api');
  const item = (w.state.articles || []).find((a: any) => a.path === path);
  const variants: string[] = Array.isArray(item?.flags?.variants) ? item.flags.variants : [];
  const adaptEl = elById('adapt-buttons');
  if (adaptEl) {
    adaptEl.innerHTML = manual.length
      ? manual.map((p) => `<button class="btn" data-adapt="${w.esc(p.code)}">生成 <span class="platform-code">${w.esc(p.code)}</span> 变体</button>`).join('')
      : '<span class="action-hint">暂无 manual_pack 平台</span>';
  }
  const packPlat = elById('pack-platform');
  if (packPlat) {
    packPlat.innerHTML = manual.map((p) => `<option value="${w.esc(p.code)}">${w.esc(p.name || p.code)}（${w.esc(p.code)}）</option>`).join('');
  }
  const packVar = elById('pack-variant');
  if (packVar) {
    packVar.innerHTML = '<option value="">无（用原文）</option>'
      + variants.map((code) => `<option value="${w.esc(w.variantFile(path, code))}">${w.esc(code)} 变体</option>`).join('');
  }
  if (w.PB) {
    w.PB.disabled = official.length === 0;
    w.PB.title = official.length ? '仅创建公众号草稿，不提交发表' : '无 official_api 平台';
  }
  const g = pubGaps(w.state.detail, w.state.credsOK);
  const gb = elById('actions-gap');
  if (gb) {
    gb.hidden = !g;
    gb.textContent = String(g);
  }
  w.pPaint();
}

export function pRun(): void {
  const w = artWin();
  const path = w.state.detailPath;
  if (!path) { w.toast('先打开一篇文章', 'warning'); return; }
  w.state.pipe = { steps: [] };
  w.pPaint();
  w.postJSON('/api/action/pipeline', { article: path, confirm: true }).then((d) => {
    if (d.job_id) {
      const jm = elById('jobs-menu');
      if (jm) jm.hidden = false;
      w.jobsPollStop();
      w.jobsPoll = setInterval(w.refreshJobs, 3000);
    }
    return w.trackJob(d.job_id).then((j) => {
      if (j) {
        w.state.pipe = { steps: ((j.result || {}).steps || []), err: j.status === 'failed' ? j.error : '' };
        w.pPaint();
      }
    });
  }).catch((e: any) => {
    w.state.pipe.err = e.message;
    w.pPaint();
    w.toast(`金路径提交失败：${e.message}`, 'error');
  });
}

export function renderDetail(): void {
  const w = artWin();
  const path = w.state.detailPath;
  const detail = w.state.detail || {};
  const item = (w.state.articles || []).find((a: any) => a.path === path);
  w.state.rfail = detail.renderable === false ? path : '';
  w.renderSys();
  const titleEl = elById('detail-title');
  if (titleEl) titleEl.textContent = String(detail.title || (item && item.title) || path || '文章');
  const meta = detail.meta && typeof detail.meta === 'object' ? detail.meta : {};
  const bits: string[] = [];
  if (meta.date) bits.push(w.esc(meta.date));
  if (meta.author) bits.push(w.esc(meta.author));
  if (meta.theme) bits.push(`主题 ${w.esc(meta.theme)}`);
  if (item && item.chars != null) bits.push(`${w.esc(item.chars)} 字`);
  bits.push(`<span class="meta-path">${w.esc(path)}</span>`);
  const metaEl = elById('detail-meta');
  if (metaEl) metaEl.innerHTML = bits.join('<span class="meta-dot">·</span>');
  const mrBtn = elById('mark-reviewed-btn');
  if (mrBtn) mrBtn.hidden = String(detail.status || 'draft') !== 'draft';
  renderChecks(detail);
  void mountEdit();
  setTab(w.state.tab || 'edit', false);
  renderActions(path);
  const as = getApplySession();
  if (as.wbInit) as.wbInit();
  else {
    w.__loadScript('assets/views/article-apply.js')
      .then(() => as.wbInit?.())
      .catch(() => {});
  }
  artChrome(path, setTab);
}

export { renderLive };
