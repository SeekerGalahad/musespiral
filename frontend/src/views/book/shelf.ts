/**
 * `#book` 书架渲染与拉取（ENG-03 Slice 4 拆分自 index.ts）。
 */
import { BookItem, bkFilterBooks, bkRelTime, bkState, bkWin, elById, onBtn } from './pure';
import { bkDlgImport, bkDlgNew } from './dialogs';

export function bkPaintShelf(): void {
  const w = bkWin();
  const st = bkState();
  const box = elById('bk-shelf');
  if (!box) return;
  const raw = st.list || [];
  const list = bkFilterBooks(raw, st.q, st.f, st.sort);
  let h =
    '<div class="bk-sin"><div class="bk-page-head"><div><h1>书稿</h1><p class="bk-lead">' +
    raw.length +
    ' 部 · 卷章场都是磁盘上的 Markdown</p></div>' +
    (raw.length
      ? '<div class="bk-stools"><input class="input" id="bk-shelf-q" type="search" placeholder="搜索书名或标识…" value="' +
        w.esc(st.q) +
        '">' +
        '<select class="input" id="bk-shelf-sort" aria-label="排序"><option value="recent"' +
        (st.sort === 'recent' ? ' selected' : '') +
        '>最近编辑</option><option value="chars"' +
        (st.sort === 'chars' ? ' selected' : '') +
        '>字数最多</option><option value="title"' +
        (st.sort === 'title' ? ' selected' : '') +
        '>书名</option></select></div>'
      : '') +
    '<div class="bk-page-actions"><button class="btn" id="bk-import-btn" type="button">导入</button>' +
    '<button class="btn btn-primary" id="bk-new-btn" type="button">新建书稿</button></div></div>';
  if (!raw.length) {
    h +=
      '<div class="bk-empty" data-k="guide"><h2>从一句话大纲，或者从已有的稿子开始</h2>' +
      '<p>三种起点：新建空书稿、把已有的小说 TXT 按章节切开、把创作工坊里的小说会话升级成书稿。定稿之后，设定、伏笔和多声线有声书都从这一份稿子长出来。</p>' +
      '<div class="bk-empty-actions"><button class="btn" id="bk-empty-import-btn" type="button">导入已有稿子</button>' +
      '<button class="btn btn-primary" id="bk-empty-new-btn" type="button">新建书稿</button></div></div></div>';
    box.innerHTML = h;
    onBtn('bk-new-btn', bkDlgNew);
    onBtn('bk-import-btn', () => bkDlgImport(bkLoadShelf));
    onBtn('bk-empty-new-btn', bkDlgNew);
    onBtn('bk-empty-import-btn', () => bkDlgImport(bkLoadShelf));
    return;
  }
  const latest = raw[0];
  if (latest && !st.q && st.f === 'all') {
    const rHash =
      'book?slug=' +
      encodeURIComponent(latest.slug) +
      (latest.last_node_id ? '&node=' + encodeURIComponent(latest.last_node_id) : '');
    const rMeta =
      Number(latest.chars || 0).toLocaleString('zh-CN') +
      ' 字 · ' +
      bkRelTime(latest.updated_at) +
      (latest.last_node_title ? ' · ' + w.esc(latest.last_node_title) : '');
    h +=
      '<div class="bk-resume"><div><span class="bk-resume-k">继续写作 · 最近编辑</span>' +
      '<span class="bk-resume-t">《' +
      w.esc(latest.title || latest.slug) +
      '》</span>' +
      '<span class="bk-resume-m num">' +
      rMeta +
      '</span></div>' +
      '<button class="btn btn-primary" id="bk-resume-btn" type="button" data-rhash="' +
      w.esc(rHash) +
      '">继续写作</button></div>';
  }
  const overCnt = raw.filter((b) => b.alerts && (b.alerts.hooks_overdue || 0) > 0).length;
  h +=
    '<div class="bk-sbar" role="group" aria-label="书架筛选">' +
    '<button class="bk-sch" type="button" data-bkf="all" aria-pressed="' +
    (st.f === 'all' ? 'true' : 'false') +
    '">全部 ' +
    raw.length +
    '</button>' +
    (overCnt
      ? '<button class="bk-sch" type="button" data-bkf="overdue" aria-pressed="' +
        (st.f === 'overdue' ? 'true' : 'false') +
        '">含逾期伏笔 ' +
        overCnt +
        '</button>'
      : '') +
    '</div>';
  if (!list.length) {
    h += '<div class="bk-empty"><p>没有匹配当前筛选条件的书稿。</p></div></div>';
    box.innerHTML = h;
  } else {
    h += '<div class="bk-shelf-grid">';
    list.forEach((b: BookItem) => {
      const target = Number(b.target_chars || b.target || 0);
      const chars = Number(b.chars || 0);
      const pct = target ? Math.min(100, Math.round((chars / target) * 100)) : 0;
      const warn =
        b.alerts && b.alerts.hooks_overdue
          ? '<span class="badge badge-warn">' + Number(b.alerts.hooks_overdue) + ' 条伏笔逾期</span>'
          : '';
      const foot = b.last_node_title
        ? '最近编辑 ' + bkRelTime(b.updated_at) + ' · ' + w.esc(b.last_node_title)
        : '最近编辑 ' + bkRelTime(b.updated_at);
      const prog = target
        ? '<div class="bar" role="progressbar" aria-valuenow="' +
          pct +
          '" aria-valuemin="0" aria-valuemax="100" aria-label="全书进度"><span style="width:' +
          pct +
          '%"></span></div>'
        : '<p class="bk-free-line">自由篇幅 · 未设目标字数</p>';
      h +=
        '<article class="bk-book-card" tabindex="0" role="button" data-bkslug="' +
        w.esc(b.slug) +
        '" aria-label="打开《' +
        w.esc(b.title || b.slug) +
        '》">' +
        '<div class="bk-book-top"><span class="bk-kind-tag">' +
        w.esc(b.kind || '长篇') +
        '</span>' +
        warn +
        '</div>' +
        '<h2>' +
        w.esc(b.title || b.slug) +
        '</h2>' +
        '<p class="bk-book-meta num">' +
        Number(b.chapters || 0) +
        ' 章 · ' +
        Number(chars).toLocaleString('zh-CN') +
        (target ? ' / ' + Number(target).toLocaleString('zh-CN') + ' 字' : ' 字') +
        '</p>' +
        prog +
        '<p class="bk-book-foot">' +
        foot +
        '</p></article>';
    });
    h += '</div></div>';
    box.innerHTML = h;
  }
  onBtn('bk-new-btn', bkDlgNew);
  onBtn('bk-import-btn', () => bkDlgImport(bkLoadShelf));
  const resumeBtn = elById('bk-resume-btn');
  if (resumeBtn) {
    resumeBtn.addEventListener('click', () => {
      location.hash = resumeBtn.getAttribute('data-rhash') || '#book';
    });
  }
  const qEl = elById<HTMLInputElement>('bk-shelf-q');
  qEl?.addEventListener('input', (e) => {
    st.q = (e.target as HTMLInputElement).value || '';
    bkPaintShelf();
    const qi = elById<HTMLInputElement>('bk-shelf-q');
    if (qi) {
      qi.focus();
      qi.setSelectionRange(st.q.length, st.q.length);
    }
  });
  const sEl = elById<HTMLSelectElement>('bk-shelf-sort');
  sEl?.addEventListener('change', (e) => {
    st.sort = (e.target as HTMLSelectElement).value || 'recent';
    bkPaintShelf();
  });
  box.querySelectorAll('.bk-sch').forEach((ch) => {
    ch.addEventListener('click', () => {
      st.f = ch.getAttribute('data-bkf') || 'all';
      bkPaintShelf();
    });
  });
  box.querySelectorAll('.bk-book-card').forEach((card) => {
    const open = () => {
      location.hash = 'book?slug=' + encodeURIComponent(card.getAttribute('data-bkslug') || '');
    };
    card.addEventListener('click', open);
    card.addEventListener('keydown', (e) => {
      const ke = e as KeyboardEvent;
      if (ke.key === 'Enter' || ke.key === ' ') {
        ke.preventDefault();
        open();
      }
    });
  });
}

export async function bkLoadShelf(force: boolean): Promise<void> {
  const w = bkWin();
  const st = bkState();
  if (st.list && !force) {
    bkPaintShelf();
    return;
  }
  const g = ++st.seq;
  const box = elById('bk-shelf');
  if (box) {
    box.innerHTML =
      '<div class="bk-page-head"><div><h1>书稿</h1></div></div><div class="bk-shelf-grid">' +
      w.skelCards(4) +
      '</div>';
  }
  try {
    const d = await w.getJSON('/api/books');
    if (g !== st.seq) return;
    st.list = ((d && d.books) || []).slice().sort((a: BookItem, b: BookItem) =>
      String(b.updated_at || '').localeCompare(String(a.updated_at || '')),
    );
    bkPaintShelf();
  } catch (err) {
    if (g !== st.seq) return;
    if (box) {
      box.innerHTML =
        '<div class="bk-page-head"><div><h1>书稿</h1></div></div>' +
        '<div class="bk-empty"><h2>书架读取失败</h2><p>' +
        w.esc((err as Error).message || '服务未响应') +
        '</p><div class="bk-page-actions"><button class="btn" id="bk-shelf-retry" type="button">重试</button></div></div>';
    }
    onBtn('bk-shelf-retry', () => {
      void bkLoadShelf(true);
    });
  }
}
