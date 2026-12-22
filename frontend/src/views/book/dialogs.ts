/**
 * `#book` 对话框基础设施 + 新建书稿 / 导入书稿对话框（ENG-03 Slice 4）。
 */
import { bkSlug, bkState, bkWin, elById, onBtn } from './pure';

export function bkCloseDlg(): void {
  const st = bkState();
  const host = elById('bk-dlg-host');
  if (host) host.innerHTML = '';
  elById('bk-shelf')?.removeAttribute('inert');
  elById('bk-desk')?.removeAttribute('inert');
  const prev = st.lastFocus as HTMLElement | null;
  if (prev && document.contains(prev) && typeof prev.focus === 'function') prev.focus();
  st.lastFocus = null;
}

export function bkOpenDlg(inner: string, wide?: boolean): HTMLElement {
  const st = bkState();
  st.lastFocus = document.activeElement;
  const host = elById('bk-dlg-host')!;
  host.innerHTML = '';
  const bd = document.createElement('div');
  bd.className = 'bk-dlg-backdrop';
  const dlg = document.createElement('div');
  dlg.className = 'bk-dlg' + (wide ? ' bk-dlg-wide' : '');
  dlg.setAttribute('role', 'dialog');
  dlg.setAttribute('aria-modal', 'true');
  dlg.setAttribute('aria-labelledby', 'bk-dlg-title');
  bd.appendChild(dlg);
  host.appendChild(bd);
  elById('bk-shelf')?.setAttribute('inert', '');
  elById('bk-desk')?.setAttribute('inert', '');
  dlg.innerHTML = inner;
  bd.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      bkCloseDlg();
    } else if (e.key === 'Tab') {
      const f = Array.from(
        dlg.querySelectorAll<HTMLElement>('button,input,select,textarea,[href]'),
      ).filter((x) => !(x as HTMLButtonElement).disabled && x.offsetParent !== null);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement as HTMLElement);
      if (e.shiftKey && i <= 0) {
        e.preventDefault();
        f[f.length - 1].focus();
      } else if (!e.shiftKey && (i < 0 || i === f.length - 1)) {
        e.preventDefault();
        f[0].focus();
      }
    }
  });
  return dlg;
}

function bkFillTemplates(): void {
  const w = bkWin();
  w.getJSON('/api/deconstruct')
    .then((d) => {
      const sel = elById<HTMLSelectElement>('bk-nb-tpl');
      const wrap = elById('bk-nb-tpl-f');
      const list = (d && d.templates) || [];
      if (!sel || !wrap || !list.length) return;
      list.forEach((t: { name?: string; beats?: number }) => {
        if (!t || !t.name) return;
        const o = document.createElement('option');
        o.value = String(t.name);
        o.textContent = String(t.name) + (t.beats ? '（' + Number(t.beats) + ' 拍）' : '');
        sel.appendChild(o);
      });
      wrap.hidden = false;
    })
    .catch(() => {
      /* 配方读面不可用 → 保持隐藏，建书照常 */
    });
}

export function bkCreate(): void {
  const w = bkWin();
  const st = bkState();
  const titleEl = elById<HTMLInputElement>('bk-nb-title');
  const t = (titleEl?.value || '').trim();
  if (!t) {
    const e0 = elById('bk-nb-err');
    if (e0) {
      e0.textContent = '给书稿起个名字';
      e0.hidden = false;
    }
    titleEl?.focus();
    return;
  }
  const targetVal = elById<HTMLInputElement>('bk-nb-target')?.value || '';
  const target = parseInt(targetVal.replace(/[^0-9]/g, ''), 10) || 0;
  const tpl = elById<HTMLSelectElement>('bk-nb-tpl');
  const template = tpl && tpl.value ? tpl.value : '';
  const go = elById<HTMLButtonElement>('bk-nb-go');
  if (go) go.disabled = true;
  const kind = elById<HTMLSelectElement>('bk-nb-kind')?.value || 'novel';
  const body: Record<string, unknown> = {
    confirm: true,
    slug: bkSlug(t),
    title: t,
    kind,
    target_chars: target,
  };
  if (template && template !== 'blank') body.template = template;
  w.postJSON('/api/book/create', body)
    .then((r) => {
      bkCloseDlg();
      st.list = null;
      w.toast('书稿已创建', w.OK);
      const slug = (r && r.slug) || '';
      location.hash = slug ? 'book?slug=' + encodeURIComponent(slug) : '#book';
    })
    .catch((err: Error) => {
      if (go) go.disabled = false;
      const e = elById('bk-nb-err');
      if (e) {
        e.textContent = err.message || '创建失败';
        e.hidden = false;
      }
    });
}

export function bkDlgNew(): void {
  bkOpenDlg(
    '<h2 id="bk-dlg-title">新建书稿</h2>' +
      '<div class="bk-field"><label for="bk-nb-title">书名</label><input class="input" id="bk-nb-title" type="text">' +
      '<p class="hint">目录名从书名生成，中文标题只显示在书里；改名不断历史。</p>' +
      '<p class="bk-field-error" id="bk-nb-err" role="alert" hidden></p></div>' +
      '<div class="bk-field"><label for="bk-nb-kind">类型</label><select class="input" id="bk-nb-kind"><option value="novel">长篇小说</option><option value="shorts">短篇小说集</option><option value="course">课程或专栏</option></select></div>' +
      '<div class="bk-field"><label for="bk-nb-target">目标字数</label><input class="input" id="bk-nb-target" type="text" inputmode="numeric" value="300000"></div>' +
      '<div class="bk-field" id="bk-nb-tpl-f" hidden><label for="bk-nb-tpl">拆书节拍配方</label>' +
      '<select class="input" id="bk-nb-tpl"><option value="blank">不使用模板（空白书稿）</option></select>' +
      '<p class="hint">套用配方后首章自动携带模板节拍表，正文照常从零写。</p></div>' +
      '<div class="bk-dlg-foot"><button class="btn" id="bk-nb-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-nb-go" type="button">创建</button></div>',
  );
  const ti = elById<HTMLInputElement>('bk-nb-title');
  ti?.focus();
  ti?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      bkCreate();
    }
  });
  onBtn('bk-nb-cancel', bkCloseDlg);
  onBtn('bk-nb-go', bkCreate);
  bkFillTemplates();
}

function bkImErr(t: string): void {
  const e = elById('bk-im-err');
  if (e) {
    e.textContent = t;
    e.hidden = false;
  }
}

export function bkDlgImport(reloadShelf: (force: boolean) => Promise<void>): void {
  const w = bkWin();
  const st = bkState();
  bkOpenDlg(
    '<h2 id="bk-dlg-title">导入为书稿</h2><p>原文不动，导入是复制。</p>' +
      '<div class="bk-field"><label for="bk-im-src">来源</label><select class="input" id="bk-im-src">' +
      '<option value="txt">已有的小说 TXT（按「第 X 章」切章）</option>' +
      '<option value="articles">一篇或多篇文章（每篇一章）</option>' +
      '<option value="compose">创作工坊里的小说会话</option></select>' +
      '<p class="hint">切不出来的部分按 5000 字切块，并提示「未识别章节结构」。</p></div>' +
      '<div class="bk-field" id="bk-im-file-f" hidden><label for="bk-im-path">工作区内的 TXT 路径</label><input class="input" id="bk-im-path" type="text" placeholder="如 草稿.txt"><p class="hint">原文不动，导入是复制；按「第 X 章」切章，切不出来的部分按 5000 字切块。</p></div>' +
      '<div class="bk-field" id="bk-im-paths-f" hidden><label for="bk-im-paths">文章路径</label>' +
      '<div id="bk-im-art-pick" class="bk-im-list" hidden aria-label="可选文章列表"></div>' +
      '<input class="input" id="bk-im-paths" type="text" placeholder="可从上方勾选，或手动填路径（逗号分隔）"><p class="hint">每篇成为一章，原文不动。</p></div>' +
      '<div class="bk-field" id="bk-im-session-f" hidden><label for="bk-im-session">创作工坊会话</label>' +
      '<select class="input" id="bk-im-sess-pick" hidden aria-label="选择创作工坊会话" style="margin-bottom:6px"><option value="">从已有会话选择…</option></select>' +
      '<input class="input" id="bk-im-session" type="text" placeholder="会话 slug"><p class="hint">按会话的章节切分落为章节，原会话保留不动。</p></div>' +
      '<p class="bk-field-error" id="bk-im-err" role="alert" hidden></p>' +
      '<div class="bk-dlg-foot"><button class="btn" id="bk-im-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-im-go" type="button">开始导入</button></div>',
  );
  const sel = elById<HTMLSelectElement>('bk-im-src')!;
  let artLoaded = false;
  let sessLoaded = false;
  const loadArts = () => {
    if (artLoaded) return;
    artLoaded = true;
    w.getJSON('/api/articles')
      .then((d) => {
        const box = elById('bk-im-art-pick');
        const inp = elById<HTMLInputElement>('bk-im-paths');
        const list = (d && d.articles) || [];
        if (!box || !box.isConnected || !list.length) return;
        box.innerHTML = '';
        list.slice(0, 30).forEach((a: { path?: string; title?: string }) => {
          if (!a || !a.path) return;
          const lb = document.createElement('label');
          const cb = document.createElement('input');
          cb.type = 'checkbox';
          cb.value = String(a.path);
          cb.addEventListener('change', () => {
            if (!inp) return;
            let cur = (inp.value || '')
              .split(/[,，]/)
              .map((x) => x.trim())
              .filter(Boolean);
            if (cb.checked) {
              if (cur.indexOf(cb.value) < 0) cur.push(cb.value);
            } else {
              cur = cur.filter((x) => x !== cb.value);
            }
            inp.value = cur.join(', ');
          });
          const sp = document.createElement('span');
          sp.textContent = (a.title ? String(a.title) + ' · ' : '') + String(a.path);
          lb.append(cb, sp);
          box.appendChild(lb);
        });
        box.hidden = !box.childNodes.length;
      })
      .catch(() => {
        /* 拉取失败保留手动输入 */
      });
  };
  const loadSess = () => {
    if (sessLoaded) return;
    sessLoaded = true;
    w.getJSON('/api/compose')
      .then((d) => {
        const pk = elById<HTMLSelectElement>('bk-im-sess-pick');
        const inp = elById<HTMLInputElement>('bk-im-session');
        const list = (d && d.sessions) || [];
        if (!pk || !pk.isConnected || !list.length) return;
        list.forEach((s: { slug?: string; title?: string }) => {
          if (!s || !s.slug) return;
          const o = document.createElement('option');
          o.value = String(s.slug);
          o.textContent = s.title ? String(s.title) + ' (' + String(s.slug) + ')' : String(s.slug);
          pk.appendChild(o);
        });
        pk.addEventListener('change', () => {
          if (inp && pk.value) inp.value = pk.value;
        });
        pk.hidden = false;
      })
      .catch(() => {
        /* 拉取失败保留手动输入 */
      });
  };
  const sync = () => {
    const v = sel.value;
    const f1 = elById('bk-im-file-f');
    const f2 = elById('bk-im-paths-f');
    const f3 = elById('bk-im-session-f');
    if (f1) f1.hidden = v !== 'txt';
    if (f2) f2.hidden = v !== 'articles';
    if (f3) f3.hidden = v !== 'compose';
    if (v === 'articles') loadArts();
    if (v === 'compose') loadSess();
  };
  sel.addEventListener('change', sync);
  sync();
  const doImport = async (payload: { slug: string; source: Record<string, unknown> }) => {
    const go = elById<HTMLButtonElement>('bk-im-go');
    const err = elById('bk-im-err');
    if (err) err.hidden = true;
    if (go) {
      go.disabled = true;
      go.textContent = '导入中…';
    }
    try {
      const r = await w.postJSON('/api/book/import', {
        confirm: true,
        slug: payload.slug,
        source: payload.source,
      });
      if (r && r.job_id) {
        w.toast('已入队（进度见右上任务中心）', w.OK);
        const j = await w.waitForJob(r.job_id);
        if (j.status === 'failed') throw new Error(j.error || '导入失败');
        bkCloseDlg();
        st.list = null;
        const res = j.result || {};
        w.toast(
          '导入完成：' +
            Number(res.chapters || 0) +
            ' 章' +
            (res.warned ? '（部分未识别章节结构，按 5000 字切块）' : ''),
          w.OK,
        );
        const slug = res.slug || r.slug || payload.slug || '';
        location.hash = slug ? 'book?slug=' + encodeURIComponent(slug) : '#book';
        void reloadShelf(true);
        return;
      }
      bkCloseDlg();
      st.list = null;
      w.toast('导入完成：' + Number((r && r.chapters) || 0) + ' 章', w.OK);
      location.hash = r && r.slug ? 'book?slug=' + encodeURIComponent(r.slug) : '#book';
      void reloadShelf(true);
    } catch (e2) {
      if (go) {
        go.disabled = false;
        go.textContent = '开始导入';
      }
      bkImErr((e2 as Error).message || '导入失败');
    }
  };
  onBtn('bk-im-cancel', bkCloseDlg);
  onBtn('bk-im-go', () => {
    const v = sel.value;
    if (v === 'txt') {
      const path = (elById<HTMLInputElement>('bk-im-path')?.value || '').trim();
      if (!path) {
        bkImErr('填 TXT 在工作区内的相对路径');
        return;
      }
      void doImport({ slug: bkSlug(path.replace(/\.[^.]+$/, '')), source: { type: 'txt', path } });
      return;
    }
    if (v === 'articles') {
      const paths = (elById<HTMLInputElement>('bk-im-paths')?.value || '')
        .split(/[,，]/)
        .map((x) => x.trim())
        .filter(Boolean);
      if (!paths.length) {
        bkImErr('填至少一个文章路径');
        return;
      }
      void doImport({
        slug: bkSlug(paths[0].replace(/\.[^.]+$/, '')),
        source: { type: 'articles', paths },
      });
      return;
    }
    const session = (elById<HTMLInputElement>('bk-im-session')?.value || '').trim();
    if (!session) {
      bkImErr('填创作工坊会话的 slug');
      return;
    }
    void doImport({ slug: session, source: { type: 'compose', session } });
  });
}
