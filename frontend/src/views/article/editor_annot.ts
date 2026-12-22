/**
 * `#article` 行号同步与划词批注模块（ENG-03 Slice 3，自 editor.ts 拆分）。
 */
import { artWin, elById } from './pure';

export function syncGutter(): void {
  const w = artWin();
  if (!w.EA || !w.EG || !w.AA) return;
  const n = w.EA.value.split('\n').length;
  let out = '';
  for (let i = 1; i <= n; i++) out += `${i}\n`;
  w.EG.textContent = out;
  w.AA.disabled = !(w.state.annotations && w.state.annotations.length);
}

export function renderAnnotations(): void {
  const w = artWin();
  const a: Array<Record<string, any>> = w.state.annotations || [];
  const titleEl = elById('annot-title');
  if (titleEl) titleEl.textContent = `批注（${a.length}）`;
  const listEl = elById('annot-list');
  if (!listEl) return;
  listEl.innerHTML = a.length
    ? a.map((x) => {
      const range = x.line_start === x.line_end
        ? `第 ${w.esc(x.line_start)} 行`
        : `第 ${w.esc(x.line_start)}–${w.esc(x.line_end)} 行`;
      return `<div class="annot-row"><div class="annot-meta"><b>${range}</b><span>${w.esc(String(x.created || '').slice(0, 16).replace('T', ' '))}</span></div>`
        + `<div>${w.esc(x.comment)}</div>`
        + `<div class="annot-ops"><button class="btn" data-annot-ai="1">按批注修改（全文）</button>`
        + `<button class="btn" data-annot-del="${w.esc(x.id)}">删除</button></div></div>`;
    }).join('')
    : '<p class="action-hint">选中正文一段文字，点浮动气泡添加批注。</p>';
}

export async function loadAnnotations(): Promise<void> {
  const w = artWin();
  try {
    const d = await w.getJSON(`/api/annotations?path=${encodeURIComponent(w.state.detailPath)}`);
    w.state.annotations = d.annotations || [];
  } catch {
    w.state.annotations = [];
  }
  renderAnnotations();
  syncGutter();
}

export function toggleAnnotate(): void {
  const side = elById('annot-side');
  const btn = elById('edit-annotate-toggle');
  if (!side || !btn) return;
  side.hidden = !side.hidden;
  btn.textContent = `批注栏：${side.hidden ? '关' : '开'}`;
}

export async function annotPost(url: string, body: Record<string, any>, msg: string): Promise<void> {
  const w = artWin();
  try {
    await w.postJSON(url, { path: w.state.detailPath, confirm: true, ...body });
    await loadAnnotations();
  } catch (err: any) {
    w.toast(`${msg}：${err.message}`, 'error');
  }
}

export function maybeBubble(): void {
  const w = artWin();
  if (!w.EA || !w.HL || !w.AB) return;
  const s = w.EA.selectionStart;
  const e = w.EA.selectionEnd;
  if (s === e || s > e || !w.EA.value.slice(s, e).trim()) {
    w.hideBubble();
    return;
  }
  w.state.sel = {
    s,
    e,
    ls: w.EA.value.slice(0, s).split('\n').length,
    le: w.EA.value.slice(0, e).split('\n').length,
  };
  w.renderHl(w.state.sel);
  const mark = w.HL.querySelector<HTMLElement>('.tk-mark');
  if (!mark) {
    w.hideBubble();
    return;
  }
  const abLines = elById('ab-lines');
  if (abLines) {
    abLines.textContent = w.state.sel.ls === w.state.sel.le
      ? `第 ${w.state.sel.ls} 行`
      : `第 ${w.state.sel.ls}–${w.state.sel.le} 行`;
  }
  w.state.bubAt = Date.now();
  w.AB.hidden = false;
  const host = elById('ed-stack')?.getBoundingClientRect();
  const r = mark.getBoundingClientRect();
  if (host) {
    w.AB.style.left = `${Math.max(4, Math.min(r.left - host.left, host.width - 292))}px`;
    const topPos = r.top - host.top - w.AB.offsetHeight - 8 >= 0
      ? r.top - host.top - w.AB.offsetHeight - 8
      : r.bottom - host.top + 8;
    w.AB.style.top = `${Math.max(0, Math.min(topPos, host.height - w.AB.offsetHeight))}px`;
  }
  const inp = elById<HTMLInputElement>('annot-input');
  if (inp) {
    inp.value = '';
    inp.focus({ preventScroll: true });
  }
}

export function submitAnnot(): void {
  const w = artWin();
  if (!w.state.sel) return;
  const c = elById<HTMLInputElement>('annot-input')?.value.trim() || '';
  if (!c) {
    w.toast('批注内容不能为空', 'error');
    return;
  }
  const sel = w.state.sel;
  w.hideBubble();
  void annotPost('/api/annotations/add', { line_start: sel.ls, line_end: sel.le, comment: c }, '添加批注失败');
}

export async function handleAnnotateDel(id: string): Promise<void> {
  await annotPost('/api/annotations/delete', { id }, '删除批注失败');
}

export async function handleAnnotateAI(artApply: (source: string, opts?: any) => void): Promise<void> {
  const w = artWin();
  const p = w.state.detailPath;
  if (!p || !(w.state.annotations && w.state.annotations.length) || !w.AA) return;
  w.AA.disabled = true;
  try {
    const d = await w.postJSON('/api/action/annotate_rewrite', { article: p, confirm: true });
    const j = await w.waitForJob(d.job_id);
    if (j.status === 'failed') {
      w.toast(`任务失败：${j.error || '未知错误'}`, 'error');
    } else {
      const out = j.result && j.result.output;
      w.toast(`AI 修改稿已生成${out ? `：${out}` : ''}`, 'success', {
        label: '应用',
        fn: () => artApply('annotated'),
      });
    }
  } catch (err: any) {
    w.toast(`AI 修改提交失败：${err.message}`, 'error');
  } finally {
    w.AA.disabled = false;
    await loadAnnotations();
  }
}
