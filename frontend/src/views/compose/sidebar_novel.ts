/**
 * `#compose` 右栏「设定集」Tab：前情提要、人物卡（挂卡/建卡）、SVG 关系图、伏笔账本。
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import type { ComposeApiClient, ComposeSessionDetail } from './api';
import { parseCharacterRelations, renderRelationGraphSvg } from './store';

const FORE_LABELS: Record<string, string> = {
  planted: '埋设',
  escalated: '推进',
  payoff: '已回收',
};

export interface NovelPaneDeps {
  api: ComposeApiClient;
  getDetail: () => ComposeSessionDetail | null;
  getSlug: () => string;
  onReload: (slug: string) => Promise<void>;
}

export interface NovelPaneController {
  render(d: ComposeSessionDetail | null): void;
  handleCommand(btn: HTMLButtonElement): Promise<void>;
  isEditing(): boolean;
}

export function createNovelPane(
  novelEl: HTMLElement,
  relBody: HTMLElement,
  foreBody: HTMLElement,
  deps: NovelPaneDeps,
): NovelPaneController {
  let editingNovelSummary = false;
  let charPoolOpen = false;
  let charCandidates: Array<{ id: string; name: string }> = [];

  const render = (d: ComposeSessionDetail | null): void => {
    if (!d || d.kind !== 'novel') {
      novelEl.innerHTML = '';
      relBody.innerHTML = '';
      foreBody.innerHTML = '';
      return;
    }

    const chars = d.characters ?? [];
    const charRows = chars.length
      ? chars
          .map((c) => {
            const rel = (c.relations ?? [])
              .map((r) => `${escHtml(r.to)}${r.relation ? `=${escHtml(r.relation)}` : ''}`)
              .join('、');
            return (
              `<div class="ms-cm2-char-row">` +
              `<div class="ms-cm2-char-main">` +
              `<strong>${escHtml(c.name)}</strong>` +
              `${c.role ? `<span class="muted"> · ${escHtml(c.role)}</span>` : ''}` +
              `${c.speech_style ? `<div class="ms-cm2-hint">${escHtml(c.speech_style)}</div>` : ''}` +
              `${rel ? `<div class="ms-cm2-hint" style="color:var(--indigo)">${rel}</div>` : ''}` +
              `</div>` +
              `<button type="button" class="btn btn-ghost btn-sm" data-cn="rm" data-id="${escHtml(c.id)}" title="卸下人物卡">×</button>` +
              `</div>`
            );
          })
          .join('')
      : `<p class="ms-cm2-hint">尚无挂卡人物</p>`;

    const poolHtml = charPoolOpen
      ? `<div class="chips" style="margin-top:6px">${
          charCandidates.length
            ? charCandidates
                .map((c) => `<button type="button" class="chip" data-cn="add" data-id="${escHtml(c.id)}">${escHtml(c.name)}</button>`)
                .join('')
            : '<span class="ms-cm2-hint">无更多人物卡</span>'
        }</div>`
      : '';

    const summaryBody = editingNovelSummary
      ? `<textarea class="input set-area" data-ns-area rows="4">${escHtml(d.novel_summary || '')}</textarea>` +
        `<div class="action-row" style="gap:6px"><button type="button" class="btn btn-primary btn-sm" data-cn="save">保存</button><button type="button" class="btn btn-sm" data-cn="cancel">取消</button></div>`
      : `<p class="ms-cm2-hint" style="white-space:pre-wrap">${escHtml((d.novel_summary || '').trim() || '暂无提要')}</p>` +
        `<div class="action-row" style="gap:6px"><button type="button" class="btn btn-sm" data-cn="refresh">🔄 AI 刷新</button><button type="button" class="btn btn-sm" data-cn="edit">✏️ 编辑</button></div>`;

    novelEl.innerHTML =
      `<div class="ms-cm2-panel-sec" style="margin-bottom:10px">` +
      `<div class="ms-cm2-sec-head"><span>📖 前情提要</span><span class="tnum" style="font-weight:400">已摘要 ${d.novel_summary_chapters ?? 0}/${d.novel?.chapters ?? 0} 章</span></div>` +
      `${summaryBody}</div>` +
      `<div class="ms-cm2-panel-sec" style="margin-bottom:10px">` +
      `<div class="ms-cm2-sec-head"><span>👥 人物卡 (${chars.length})</span>` +
      `<span style="display:flex;gap:4px"><button type="button" class="btn btn-sm" data-cn="pick">＋ 挂卡</button><button type="button" class="btn btn-sm" data-cn="new">＋ 新建</button></span></div>` +
      `${charRows}${poolHtml}</div>`;

    relBody.innerHTML = renderRelationGraphSvg(chars);

    const fore = d.foreshadowing ?? [];
    const openCnt = fore.filter((x) => x.status !== 'payoff').length;
    const foreRows = fore.length
      ? fore
          .map((x) => {
            const cls = x.status === 'payoff' ? 'pass' : x.status === 'escalated' ? 'warn' : 'queued';
            const ops =
              x.status !== 'payoff'
                ? `<button type="button" class="btn btn-sm" data-fore-op="es" data-fid="${escHtml(x.id)}">↗ 推进</button>` +
                  `<button type="button" class="btn btn-sm" data-fore-op="pay" data-fid="${escHtml(x.id)}">✓ 回收</button>`
                : `<span class="tag done">留痕</span>`;
            return (
              `<div class="ms-cm2-fore-card">` +
              `<div class="ms-cm2-fore-top">` +
              `<span><span class="badge ${cls}">${escHtml(FORE_LABELS[x.status || 'planted'] || '埋设')}</span>` +
              `${x.chapter ? ` <code class="platform-code">${escHtml(x.chapter)}</code>` : ''}</span>` +
              `<span class="ms-cm2-fore-ops">${ops}<button type="button" class="btn btn-ghost btn-sm mat-del" data-fore-op="rm" data-fid="${escHtml(x.id)}">×</button></span>` +
              `</div>` +
              `<div class="ms-cm2-fore-note">${escHtml(x.note)}</div>` +
              `</div>`
            );
          })
          .join('')
      : `<p class="ms-cm2-hint">尚无伏笔——新章埋下的线索记在这里，AI 写作时会带着回收。</p>`;

    foreBody.innerHTML =
      `<p class="ms-cm2-hint tnum">未回收 ${openCnt} / 共 ${fore.length} 条（生成 prompt 自动携带）</p>` +
      foreRows +
      `<div class="action-row" style="margin-top:6px;gap:6px">` +
      `<input class="input" data-fore-note placeholder="伏笔描述" style="flex:1;min-width:110px">` +
      `<input class="input" data-fore-ch placeholder="章节" style="width:68px">` +
      `<button type="button" class="btn btn-sm" data-fore-add>＋ 埋伏笔</button>` +
      `</div>`;
  };

  const openNewCharModal = (): void => {
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.innerHTML =
      `<div class="modal" role="dialog" aria-modal="true" aria-label="新建人物">` +
      `<h3 class="modal-title">新建人物</h3>` +
      `<div style="display:flex;flex-direction:column;gap:8px;margin-bottom:12px">` +
      `<input class="input" data-ch="name" placeholder="姓名">` +
      `<input class="input" data-ch="role" placeholder="角色">` +
      `<input class="input" data-ch="appearance" placeholder="外貌">` +
      `<input class="input" data-ch="speech_style" placeholder="说话风格">` +
      `<textarea class="input set-area" data-ch="key_events" rows="2" placeholder="关键事件（每行一条）"></textarea>` +
      `<textarea class="input set-area" data-ch="relations" rows="2" placeholder="人物关系（每行：人物名=关系，如 陈默=宿敌）"></textarea>` +
      `</div>` +
      `<div class="modal-actions">` +
      `<button type="button" class="btn" data-ch-cancel>取消</button>` +
      `<button type="button" class="btn btn-primary" data-ch-ok>建卡</button>` +
      `</div></div>`;
    document.body.appendChild(ov);
    ov.querySelector<HTMLInputElement>('[data-ch="name"]')?.focus();
    const close = (): void => {
      document.removeEventListener('keydown', onEsc);
      ov.remove();
    };
    const onEsc = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') close();
    };
    document.addEventListener('keydown', onEsc);
    ov.addEventListener('click', (e) => { if (e.target === ov) close(); });
    ov.querySelector('[data-ch-cancel]')?.addEventListener('click', close);
    ov.querySelector<HTMLButtonElement>('[data-ch-ok]')?.addEventListener('click', async (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      const slug = deps.getSlug();
      const val = (k: string): string =>
        (ov.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[data-ch="${k}"]`)?.value || '').trim();
      const name = val('name');
      if (!name) { showToast('姓名不能为空', 'err'); return; }
      btn.disabled = true;
      try {
        const res = await deps.api.novelSummaryAction(slug, {
          action: 'character_create',
          name,
          role: val('role'),
          appearance: val('appearance'),
          speech_style: val('speech_style'),
          key_events: val('key_events').split('\n').map((s) => s.trim()).filter(Boolean),
          relations: parseCharacterRelations(val('relations')),
        });
        const matId = (res.material as { id?: string } | undefined)?.id;
        if (matId) await deps.api.novelSummaryAction(slug, { action: 'character_add', id: matId });
        close();
        showToast(`已建卡：${name}`, 'ok');
        await deps.onReload(slug);
      } catch (err) {
        showToast(`建卡失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        btn.disabled = false;
      }
    });
  };

  const handleCommand = async (btn: HTMLButtonElement): Promise<void> => {
    const cmd = btn.getAttribute('data-cn') || '';
    const slug = deps.getSlug();
    if (!slug) return;
    if (cmd === 'edit' || cmd === 'cancel') {
      editingNovelSummary = cmd === 'edit';
      render(deps.getDetail());
      return;
    }
    if (cmd === 'new') { openNewCharModal(); return; }
    if (cmd === 'pick') {
      charPoolOpen = !charPoolOpen;
      if (charPoolOpen) {
        try {
          const all = await deps.api.listCharacterMaterials();
          const attached = new Set((deps.getDetail()?.characters ?? []).map((c) => c.id));
          charCandidates = all
            .filter((x) => !attached.has(x.id))
            .map((x) => ({ id: x.id, name: String(x.payload?.meta?.name || x.title || x.id) }));
        } catch {
          charCandidates = [];
        }
      }
      render(deps.getDetail());
      return;
    }
    btn.disabled = true;
    try {
      if (cmd === 'save') {
        const val = novelEl.querySelector<HTMLTextAreaElement>('[data-ns-area]')?.value || '';
        await deps.api.novelSummaryAction(slug, { summary: val });
        editingNovelSummary = false;
      } else if (cmd === 'refresh') {
        await deps.api.novelSummaryAction(slug, {});
      } else if (cmd.startsWith('k:')) {
        await deps.api.novelSummaryAction(slug, { action: 'kind', kind: cmd.slice(2) });
      } else if (cmd === 'rm' || cmd === 'add') {
        await deps.api.novelSummaryAction(slug, {
          action: cmd === 'rm' ? 'character_remove' : 'character_add',
          id: btn.getAttribute('data-id') || '',
        });
      }
      await deps.onReload(slug);
    } catch (err) {
      if (!isAbortError(err)) showToast(`操作失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      btn.disabled = false;
    }
  };

  novelEl.addEventListener('click', (ev) => {
    const btn = (ev.target as HTMLElement | null)?.closest<HTMLButtonElement>('[data-cn]');
    if (btn) void handleCommand(btn);
  });

  foreBody.addEventListener('click', async (ev) => {
    const t = ev.target as HTMLElement | null;
    const slug = deps.getSlug();
    if (!t || !slug) return;
    const addBtn = t.closest<HTMLButtonElement>('[data-fore-add]');
    if (addBtn) {
      const note = (foreBody.querySelector<HTMLInputElement>('[data-fore-note]')?.value || '').trim();
      const ch = (foreBody.querySelector<HTMLInputElement>('[data-fore-ch]')?.value || '').trim();
      if (!note) { showToast('伏笔描述不能为空', 'err'); return; }
      addBtn.disabled = true;
      try {
        await deps.api.novelSummaryAction(slug, { action: 'foreshadow_add', note, chapter: ch });
        await deps.onReload(slug);
      } catch (err) {
        showToast(`埋伏笔失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        addBtn.disabled = false;
      }
      return;
    }
    const opBtn = t.closest<HTMLButtonElement>('[data-fore-op]');
    if (opBtn) {
      const op = opBtn.getAttribute('data-fore-op');
      const fid = opBtn.getAttribute('data-fid') || '';
      opBtn.disabled = true;
      try {
        if (op === 'rm') {
          await deps.api.novelSummaryAction(slug, { action: 'foreshadow_remove', id: fid });
        } else {
          await deps.api.novelSummaryAction(slug, {
            action: 'foreshadow_update',
            id: fid,
            status: op === 'es' ? 'escalated' : 'payoff',
          });
        }
        await deps.onReload(slug);
      } catch (err) {
        showToast(`伏笔操作失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        opBtn.disabled = false;
      }
    }
  });

  return { render, handleCommand, isEditing: () => editingNovelSummary };
}
