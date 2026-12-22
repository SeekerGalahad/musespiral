/**
 * `#book` 编译成书对话框（预检三态行 + 血统卡；ENG-03 Slice 4 拆分自 dialogs.ts）。
 */
import { bkCheckRow, bkState, bkWin, elById, onBtn } from './pure';
import { bkCloseDlg, bkOpenDlg } from './dialogs';

export async function bkDlgCompile(): Promise<void> {
  const w = bkWin();
  const st = bkState();
  if (!st.slug) return;
  st.lastFocus = document.activeElement;
  bkOpenDlg(
    '<h2 id="bk-dlg-title">编译成书</h2>' +
      '<div class="bk-field"><label for="bk-cf-profile">输出格式</label><select class="input" id="bk-cf-profile" disabled></select>' +
      '<p class="hint">格式是一套编译配置档案：标题模板、段间距、要不要卷标。</p></div>' +
      '<div id="bk-cf-checks"><p class="hint" id="bk-cf-state">正在读预检…</p></div>' +
      '<div id="bk-prov-host"></div>' +
      '<div class="bk-dlg-foot"><button class="btn" id="bk-prov-btn" type="button">查血统</button><button class="btn" id="bk-cf-cancel" type="button">取消</button><button class="btn btn-primary" id="bk-cf-go" type="button" disabled>开始编译</button></div>',
  );
  onBtn('bk-cf-cancel', bkCloseDlg);
  onBtn('bk-prov-btn', () => {
    const host = elById('bk-prov-host') as
      | (HTMLElement & { _pt?: number; _ph?: { destroy?: () => void } })
      | null;
    if (!host || !st.slug) return;
    const v = w.__msDist?.views;
    if (!v || !v.loadD1Panels) {
      host.textContent = '血统面板尚未就绪';
      return;
    }
    const ticket = (host._pt = (host._pt || 0) + 1);
    v.loadD1Panels()
      .then((p) => p.loadProvenanceCard())
      .then((mod) => {
        if (ticket !== host._pt || !host.isConnected) return;
        if (host._ph && host._ph.destroy) host._ph.destroy();
        host._ph = mod.mountProvenanceCard(host, { targetType: 'book', target: st.slug });
      })
      .catch((err: Error) => {
        host.textContent = '血统面板装载失败：' + ((err && err.message) || '未知错误');
      });
  });
  let profiles: Record<string, string> = {};
  let issues: Array<{ level?: string; code?: string; msg?: string; detail?: string }> = [];
  try {
    const d = await w.getJSON('/api/book?slug=' + encodeURIComponent(st.slug));
    profiles = (d.book && d.book.compile_profiles) || {};
    issues = (d.preflight && d.preflight.compile) || [];
  } catch (err) {
    const stateEl = elById('bk-cf-state');
    if (stateEl) stateEl.textContent = '预检读取失败：' + ((err as Error).message || '服务未响应');
    return;
  }
  const sel = elById<HTMLSelectElement>('bk-cf-profile')!;
  const DEFAULT_PROFILES: Record<string, string> = {
    epub3: 'EPUB 3 电子书（epub3）',
    docx_review: 'Word 审稿稿（docx_review）',
    qidian_txt: '起点排版 TXT（qidian_txt）',
    reader_txt: '纯阅读 TXT（reader_txt）',
    pdf: '排版 PDF（pdf）',
  };
  let keys = Object.keys(profiles);
  if (!keys.length) keys = Object.keys(DEFAULT_PROFILES);
  keys.forEach((k) => {
    const o = document.createElement('option');
    o.value = k;
    o.textContent = profiles[k] || DEFAULT_PROFILES[k] || k;
    sel.appendChild(o);
  });
  sel.disabled = false;
  const box = elById('bk-cf-checks')!;
  box.innerHTML = '';
  let blocked = false;
  (issues || []).forEach((it) => {
    const lvl = it.level === 'error' ? 'error' : it.level === 'ok' ? 'ok' : 'warn';
    if (lvl === 'error') blocked = true;
    box.insertAdjacentHTML('beforeend', bkCheckRow(lvl, it.msg || it.code || '检查项', it.detail || ''));
  });
  if (!(issues || []).length) {
    box.insertAdjacentHTML('beforeend', bkCheckRow('ok', '预检通过', '没有发现会阻塞编译的问题。'));
  }
  const go = elById<HTMLButtonElement>('bk-cf-go')!;
  go.disabled = blocked;
  go.title = blocked ? '预检有阻塞项，先处理再编译' : '';
  onBtn('bk-cf-go', () => {
    go.disabled = true;
    go.textContent = '编译中…';
    w.postJSON('/api/book/compile', { confirm: true, slug: st.slug, profile: sel.value })
      .then((r) => w.waitForJob(r.job_id))
      .then((j) => {
        go.disabled = !blocked;
        go.textContent = '开始编译';
        if (j.status === 'failed') {
          w.toast('编译失败：' + (j.error || '预检有阻塞项'), w.ER);
          return;
        }
        const res = j.result || {};
        w.toast(
          '编译完成：' +
            w.esc(res.output || '产物') +
            '（' +
            Number(res.units || 0) +
            ' 章 · ' +
            Number(res.bytes || 0).toLocaleString('zh-CN') +
            ' 字节）',
          w.OK,
        );
        bkCloseDlg();
      })
      .catch((err: Error) => {
        go.disabled = !blocked;
        go.textContent = '开始编译';
        w.toast('编译失败：' + (err.message || '服务未响应'), w.ER);
      });
  });
}
