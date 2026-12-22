/**
 * `#article` 变体、并排预览、质量环、A/B 标题与封面操作模块（ENG-03 Slice 3）。
 */
import {
  artWin,
  elById,
  getApplySession,
  sbsEmptyNote,
  sbsMedia,
  sbsMeta,
  sbsOptions,
  variantLocal,
} from './pure';

const SBS: { path: string; packs: Record<string, boolean> | null; platform: string } = {
  path: '',
  packs: null,
  platform: '',
};

function sbsRender(d: Record<string, any>): void {
  const w = artWin();
  const diff = d.diff || {};
  const left = elById('sbs-left');
  const right = elById('sbs-right');
  const note = elById('sbs-note');
  const diffEl = elById('sbs-diff');
  if (left) left.innerHTML = w.mdToHtml(d.original || '', w.dirOf(w.state.detailPath));
  if (!d.available) {
    if (right) right.innerHTML = sbsEmptyNote(d.note);
    if (note) note.textContent = d.note || '尚未适配';
    if (diffEl) diffEl.innerHTML = '';
    return;
  }
  if (note) {
    note.textContent = `与原文差异：+${diff.added || 0} 行 / −${diff.removed || 0} 行${diff.identical ? '（无变体直出，正文与原文一致）' : ''}`;
  }
  if (right) {
    right.innerHTML = sbsMeta(d.payload)
      + (d.media && d.media.length ? `<div class="sbs-meta">媒体清单：${sbsMedia(d.media)}</div>` : '')
      + `<div class="sbs-render">${w.mdToHtml((d.payload || {}).body || '', w.dirOf(w.state.detailPath))}</div>`;
  }
  if (diffEl) diffEl.innerHTML = diff.html || '';
}

function sbsLoad(platform: string): void {
  const w = artWin();
  if (!platform) return;
  SBS.platform = platform;
  const note = elById('sbs-note');
  const right = elById('sbs-right');
  const diffEl = elById('sbs-diff');
  if (right) right.innerHTML = '<p class="action-hint">读取中…</p>';
  if (diffEl) diffEl.innerHTML = '';
  w.getJSON(`/api/article/pack?path=${encodeURIComponent(w.state.detailPath)}&platform=${encodeURIComponent(platform)}`)
    .then((d) => { if (SBS.platform === platform) sbsRender(d); })
    .catch((err: any) => { if (note) note.textContent = `读取失败：${err.message}`; });
}

function sbsFillPlatforms(): void {
  const w = artWin();
  const manual = (w.state.platforms || []).filter((p: any) => p.route === 'manual_pack');
  const sel = elById<HTMLSelectElement>('sbs-platform');
  const note = elById('sbs-note');
  if (!sel) return;
  if (!manual.length) {
    sel.innerHTML = '';
    if (note) note.textContent = '暂无 manual_pack 平台';
    return;
  }
  sel.innerHTML = sbsOptions(manual, SBS.packs);
  let want = SBS.platform;
  const ok = want && Array.from(sel.options).some((o) => o.value === want);
  if (!ok) {
    const hit = manual.filter((p: any) => SBS.packs && SBS.packs[p.code])[0] || manual[0];
    want = hit.code;
    SBS.platform = want;
  }
  sel.value = want;
  sbsLoad(want);
}

export function sbsMount(): void {
  const w = artWin();
  if (!elById('sbs-grid')) {
    const panel = elById('panel-variants');
    if (panel) {
      panel.insertAdjacentHTML(
        'afterbegin',
        '<div class="action-group sbs-group"><h3 class="action-title">平台适配预览</h3>'
        + '<div class="action-row"><label class="field">平台 <select class="input" id="sbs-platform"></select></label>'
        + '<span class="action-hint" id="sbs-note">并排对照：左原文 · 右平台版本（物料包 payload 正文）；下方红删绿增为两版差异。</span></div>'
        + '<div class="sbs-grid" id="sbs-grid">'
        + '<div class="sbs-col"><div class="sbs-head">原文</div><div class="sbs-body" id="sbs-left"></div></div>'
        + '<div class="sbs-col"><div class="sbs-head">平台版本</div><div class="sbs-body" id="sbs-right"></div></div></div>'
        + '<div id="sbs-diff"></div></div>',
      );
      elById<HTMLSelectElement>('sbs-platform')?.addEventListener('change', function () {
        sbsLoad(this.value);
      });
    }
  }
  const p = w.state.detailPath || '';
  if (!p) {
    const note = elById('sbs-note');
    if (note) note.textContent = '先打开一篇文章';
    return;
  }
  if (SBS.path !== p || !SBS.packs) {
    SBS.path = p;
    SBS.packs = null;
    SBS.platform = '';
    w.getJSON(`/api/article/pack?path=${encodeURIComponent(p)}`).then((d) => {
      SBS.packs = {};
      (d.packs || []).forEach((x: any) => { SBS.packs![x.platform] = x.available; });
      sbsFillPlatforms();
    }).catch((err: any) => {
      SBS.packs = {};
      sbsFillPlatforms();
      const note = elById('sbs-note');
      if (note) note.textContent = `物料包清单读取失败：${err.message}`;
    });
  } else {
    sbsFillPlatforms();
  }
}

export async function renderVariants(): Promise<void> {
  const w = artWin();
  sbsMount();
  const it = (w.state.articles || []).find((a: any) => a.path === w.state.detailPath);
  const vs: string[] = (it && it.flags && it.flags.variants) || [];
  for (let i = 0; i < vs.length; i++) {
    const rel = w.variantFile(w.state.detailPath, vs[i]);
    if (w.state.vraw[rel]) continue;
    try {
      const b = await w.getJSON(`/api/article/body?path=${encodeURIComponent(rel)}`);
      w.state.vraw[rel] = { content: b.content || '', ...variantLocal(b.content || '') };
    } catch {
      w.state.vraw[rel] = { content: '', title: '', chars: 0, ok: false, msg: '读取失败' };
    }
  }
  const html = vs.map((c) => {
    const rel = w.variantFile(w.state.detailPath, c);
    const v = w.state.vraw[rel] || { content: '', chars: null, ok: false, msg: '读取中…' };
    return `<div class="card vcard"><div class="vcard-head"><span class="platform-code">${w.esc(c)}</span><b>${w.esc(w.PN[c] || c)}</b>`
      + `<span class="badge ${v.ok ? 'pass' : 'warn'}">${v.ok ? w.I('check') : w.I('warning')} ${w.esc(v.msg)}</span></div>`
      + `<h4 class="vcard-title">${w.esc(v.title || '…')}</h4>`
      + `<div class="vcard-meta">${v.chars != null ? v.chars : '…'} 字</div>`
      + `<div class="vcard-ops"><button class="btn" data-vview="${w.esc(rel)}">预览全文</button>`
      + `<button class="btn" data-vadapt="${w.esc(c)}">重新生成</button>`
      + `<button class="btn" data-vpack="${w.esc(c)}" data-vrel="${w.esc(rel)}">生成物料包</button></div></div>`;
  }).join('');
  const grid = elById('variant-grid');
  if (grid) {
    grid.innerHTML = html || `<div class="empty" style="grid-column:1/-1"><div class="empty-icon" data-icon="star">${w.I('star')}</div><div class="empty-title">还没有平台变体</div><div class="empty-text">一稿多态：用下方按钮生成 xhs / channels / douyin / zhihu 四平台改写稿。</div></div>`;
  }
}

export function openViewer(rel: string): void {
  const w = artWin();
  const show = (v: string) => {
    const t = elById('viewer-title');
    const b = elById('viewer-body');
    const dlg = elById('viewer');
    if (t) t.textContent = rel;
    if (b) b.textContent = v || '（空文件）';
    if (dlg) dlg.hidden = false;
  };
  const hit = w.state.vraw[rel];
  if (hit) { show(hit.content); return; }
  w.getJSON(`/api/article/body?path=${encodeURIComponent(rel)}`).then((b) => {
    w.state.vraw[rel] = { content: b.content || '', ...variantLocal(b.content || '') };
    show(b.content);
  }).catch((err: any) => w.toast(`读取变体失败：${err.message}`, 'error'));
}

export async function handleQualityLoop(btn: HTMLButtonElement): Promise<void> {
  const w = artWin();
  const path = w.state.detailPath;
  if (!path) { w.toast('先打开一篇文章', 'warning'); return; }
  btn.disabled = true;
  const resEl = elById('ql-result');
  if (resEl) {
    resEl.innerHTML = '<span class="badge queued" role="status">运行中…</span><span class="check-msg">多轮检查与 AI 修复进行中（每轮一次 AI 调用）</span>';
  }
  try {
    const maxRounds = +(elById<HTMLSelectElement>('ql-rounds')?.value || 3);
    const d = await w.postJSON('/api/action/quality_loop', { article: path, max_rounds: maxRounds, confirm: true });
    const j = await w.waitForJob(d.job_id);
    if (j.status === 'failed') {
      if (resEl) resEl.innerHTML = '';
      w.toast(`质量循环失败：${j.error || '未知错误'}`, 'error');
    } else {
      const r = j.result || {};
      const checks: Array<any> = Array.isArray(r.final_result) ? r.final_result : [];
      const fails = checks.filter((x) => (x.level || x[0]) === 'FAIL');
      const fixes: string[] = Array.isArray(r.fixes_applied) ? r.fixes_applied : [];
      let h = `<div class="check-row"><span class="badge ${fails.length ? 'fail' : 'pass'}">${fails.length ? `仍有 ${fails.length} 项 FAIL` : '全部通过'}</span><span class="check-msg">${w.esc(r.rounds || 1)} 轮 · ${fixes.length ? w.esc(fixes.join('；')) : '无修复'}</span></div>`;
      h += fails.map((x) => `<div class="check-row fail"><span class="badge fail">${w.esc(x.level || x[0])}</span><span class="check-msg">${w.esc(x.message || x[1] || '')}</span></div>`).join('');
      if (r.output) {
        h += `<div class="check-row"><span class="badge queued">预览</span><span class="check-msg">修复稿 <code>${w.esc(r.output)}</code>（原文未动）——用操作面板「应用质量环修复」查看并应用</span></div>`;
      }
      if (resEl) resEl.innerHTML = h;
      w.toast(`质量循环完成：${r.rounds || '?'} 轮`, 'success');
    }
  } catch (err: any) {
    if (resEl) resEl.innerHTML = '';
    w.toast(`质量循环提交失败：${err.message}`, 'error');
  } finally {
    btn.disabled = false;
  }
}

export async function handleTitleAB(btn: HTMLButtonElement): Promise<void> {
  const w = artWin();
  const path = w.state.detailPath;
  if (!path) { w.toast('先打开一篇文章', 'warning'); return; }
  btn.disabled = true;
  const resEl = elById('ab-result');
  if (resEl) resEl.innerHTML = '<span class="badge queued" role="status">生成中…</span>';
  try {
    const d = await w.postJSON('/api/action/title_ab', { article: path, confirm: true });
    const vs: Array<any> = d.variants || [];
    const source = d.source || 'heuristic';
    let h = `<p class="action-hint">候选来源：${source === 'ai' ? 'AI（三风格一次生成）' : '启发式兜底（AI 未配置或调用失败，三风格仍互异）'}——三选一；应用写回 frontmatter.title（旧版入版本池）。</p>`;
    h += vs.map((v, i) => (
      `<div class="card vcard"><div class="vcard-head"><span class="platform-code">${w.esc(v.style || '')}</span><b>候选 ${i + 1}</b></div>`
      + `<h4 class="vcard-title">${w.esc(v.title || '')}</h4>`
      + `<div class="vcard-meta">${w.esc(v.rationale || '')}</div>`
      + (v.cover_spec ? `<div class="vcard-meta">封面 spec：${w.esc(v.cover_spec.size || '')} · 「${w.esc(v.cover_spec.headline || '')}」 · ${(v.cover_spec.palette || []).join('/')}</div>` : '')
      + `<div class="vcard-ops"><button class="btn btn-primary" data-ab-apply="${w.esc(v.title || '')}" aria-label="应用标题：${w.esc(v.title || '')}">应用此标题</button></div></div>`
    )).join('');
    if (resEl) resEl.innerHTML = h;
  } catch (err: any) {
    if (resEl) resEl.innerHTML = '';
    w.toast(`A/B 标题生成失败：${err.message}`, 'error');
  } finally {
    btn.disabled = false;
  }
}

export async function handleTitleApply(
  title: string,
  btn: HTMLButtonElement,
  onDone: () => void,
): Promise<void> {
  const w = artWin();
  const path = w.state.detailPath;
  if (!path) return;
  const ok = await w.askConfirm({
    title: '应用 A/B 标题',
    message: `将「${w.detailTitle(path)}」的标题写回为：${title}（旧版入 .md.bak 版本池；frontmatter 整体重写，键序可能重排）`,
    confirmText: '应用',
  });
  if (!ok) return;
  btn.disabled = true;
  try {
    await w.postJSON('/api/action/title_ab', { article: path, mode: 'apply', title, confirm: true });
    w.toast('标题已写回（旧版在版本池）', 'success');
    await w.refreshArticleState();
    onDone();
  } catch (err: any) {
    w.toast(`写回失败：${err.message}`, 'error');
  } finally {
    btn.disabled = false;
  }
}

export function artClear(): void {
  const as = getApplySession();
  as.applied = null;
  elById('art-apply-banner')?.remove();
}

export function artApply(source: string, opts?: any): void {
  const w = artWin();
  const as = getApplySession();
  if (as.open) { as.open(source, opts); return; }
  w.__loadScript('assets/views/article-apply.js')
    .then(() => as.open?.(source, opts))
    .catch(() => w.toast('Diff 审校模块加载失败，请刷新页面重试', 'error'));
}

export function artCover(): void {
  const w = artWin();
  const as = getApplySession();
  if (!as.path) return;
  w.mgLoad().then(() => {
    const va = elById('view-article');
    va?.classList.add('ed-mg-open');
    w.MG?.mountDrawer({
      context: 'cover',
      platform: 'mp',
      onClose: () => va?.classList.remove('ed-mg-open'),
      onAdopt: (ad: any) => {
        const path = as.path;
        if (!path) return Promise.reject(new Error('未知文章（先从文章列表打开一篇）'));
        return w.postJSON('/api/action/insert_media', { id: ad.id, path, confirm: true })
          .then((j) => w.postJSON('/api/action/cover', { path, route: 'from-image', image: j.rel, write_back: true, confirm: true }))
          .then((r) => {
            if (!r || r.ok === false) throw new Error((r && r.error) || '封面生成失败');
            as.bust = Date.now();
            return w.loadDetail(path, true).then(() => w.viewRepaint('article'));
          })
          .then(() => {
            w.toast(`封面已更新 · ${w.MG_COVER.mp[0]}×${w.MG_COVER.mp[1]}`, 'success', {
              label: '打开备份',
              fn: () => { location.hash = `#article?path=${encodeURIComponent(path)}&tab=versions`; },
            });
          });
      },
    });
  }).catch((err: any) => w.toast(`生成面板加载失败：${err.message}`, 'error'));
}

export function artChrome(path: string, switchTab: (tab: string, updateHash: boolean) => void): void {
  const w = artWin();
  const as = getApplySession();
  if (as.path !== path) {
    artClear();
    if (as.close && as._session && as._session.open) as.close();
  }
  as.path = path;
  const h = elById('panel-actions');
  if (h && !elById('art-cover-btn')) {
    h.insertAdjacentHTML('afterbegin', '<div class="action-group"><h3 class="action-title">封面与视觉</h3><div class="action-row"><button class="btn" id="art-cover-btn">生成封面</button><a class="btn" id="art-design-btn">在视觉编辑器打开</a></div></div>');
    const cb = elById('art-cover-btn');
    if (cb) cb.onclick = artCover;
  }
  if (h && !elById('art-apply-qf-btn')) {
    h.insertAdjacentHTML('beforeend', '<div class="action-group"><h3 class="action-title">应用 AI 改写</h3><p class="action-hint">AI 改写 / 质量环只产预览稿，原文不动；在右栏 Diff 面板逐块审校后写入。</p><div class="action-row"><button class="btn" id="art-apply-annot-btn">应用批注改写（逐块）</button><button class="btn" id="art-apply-qf-btn">应用质量环修复</button></div></div>');
    const ab = elById('art-apply-annot-btn');
    const qb = elById('art-apply-qf-btn');
    if (ab) ab.onclick = () => artApply('annotated');
    if (qb) qb.onclick = () => artApply('quality_fix');
  }
  elById('art-design-btn')?.setAttribute('href', `#design?article=${encodeURIComponent(path)}`);
  if (!as.eb && w.EA) {
    as.eb = 1;
    w.EA.addEventListener('input', artClear);
  }
  const bn = elById('art-apply-banner');
  if (as.applied && !bn) {
    const anchor = elById('panel-edit') || elById('detail-tabs');
    anchor?.insertAdjacentHTML('beforebegin', `<div id="art-apply-banner" role="status" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 10px;padding:8px 12px;border:1px solid var(--jade);border-radius:var(--radius-card);background:var(--paper-2);font-size:var(--fs-caption)">已应用 AI 改正（${as.applied} 处）· 可回退<span style="flex:1"></span><button class="btn" id="art-apply-ver">打开版本池</button><button class="btn btn-ghost" id="art-apply-know">知道了</button></div>`);
    const kn = elById('art-apply-know');
    const vr = elById('art-apply-ver');
    if (kn) kn.onclick = artClear;
    if (vr) vr.onclick = () => switchTab('versions', true);
    const b = elById('art-apply-banner');
    if (b && !matchMedia('(prefers-reduced-motion:reduce)').matches) {
      b.style.transition = 'transform .24s var(--ease-out),opacity .24s var(--ease-out)';
      b.style.transform = 'translateY(-8px)';
      b.style.opacity = '0';
      requestAnimationFrame(() => { b.style.transform = ''; b.style.opacity = '1'; });
    }
  } else if (!as.applied && bn) {
    bn.remove();
  }
  const head = document.querySelector('.detail-head');
  if (!head) return;
  let img = elById<HTMLImageElement>('detail-cover');
  if (!img) {
    img = document.createElement('img');
    img.id = 'detail-cover';
    img.className = 'detail-cover';
    img.alt = '封面';
    head.insertBefore(img, head.firstChild);
  }
  const c = ((w.state.detail && w.state.detail.meta) || {}).cover || '';
  const k = `${c}|${as.bust}`;
  img.hidden = !c;
  if (c && img.getAttribute('data-k') !== k) {
    img.setAttribute('data-k', k);
    img.src = `/asset?path=${encodeURIComponent(w.dirOf(as.path) + c)}&t=${as.bust}`;
  }
}
