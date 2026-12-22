/**
 * `#compose` 中栏：克制块头三态裁决流（保留 / 改写 / 丢弃分段器 + `⋯` 结构操作菜单）、
 * 废弃块折叠摘要、本地块（`loc-*`）事务保护与并入上块、状态筛选与 `J/K/1/2/3` 键盘流。
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import type {
  ComposeApiClient,
  ComposeBlock,
  ComposeConflict,
  ComposeDecision,
  ComposeSessionDetail,
} from './api';
import {
  type BlockFilter,
  type ComposeWorkCopy,
  filterBlocks,
  findRound,
  mergeWorkCopy,
  prevRoundBlockIds,
  renderBlockMarkdown,
} from './store';

const ACTION_LABELS: Record<string, string> = {
  keep: '保留',
  adopt_edited: '改后采纳',
  discard: '已丢弃',
};

export interface BlocksControllerDeps {
  api: ComposeApiClient;
  getDetail: () => ComposeSessionDetail | null;
  getSlug: () => string;
  getRound: () => number;
  getEpoch: () => number;
  isDisposed: () => boolean;
  getWork: () => ComposeWorkCopy | null;
  setWork: (w: ComposeWorkCopy | null) => void;
  getSelectedBlock: () => string;
  setSelectedBlock: (id: string) => void;
  getConflicts: () => ComposeConflict[];
  getAppliedConstraintIds?: () => string[];
  onReload: (slug: string) => Promise<void>;
}

export function renderAppliedConstraintsHtml(ids: string[]): string {
  if (!ids.length) return '';
  return `<div class="ms-cm2-constraints" data-applied-constraints="${ids.length}" role="status" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:6px 10px;margin-bottom:8px;border-radius:6px;background:color-mix(in srgb,var(--jade) 10%,var(--paper-0));border:1px solid color-mix(in srgb,var(--jade) 35%,transparent)"><span class="badge pass">已应用反馈约束 ${ids.length} 条</span><span class="ms-cm2-hint">${ids.map(escHtml).join(' · ')}</span></div>`;
}

export function renderConflictsHtml(conflicts: ComposeConflict[]): string {
  if (!conflicts.length) return '';
  const rows = conflicts
    .map((x) => {
      const line = [x.block, x.character, x.rule, x.snippet, x.message].filter(Boolean).join(' | ');
      return `<p class="ms-cm2-hint">· ${escHtml(line)}</p>`;
    })
    .join('');
  return `<div class="ms-cm2-conf" role="status"><b style="color:var(--amber)">⚠ 人物卡冲突 ${conflicts.length} 条 · 仅提示，正文未改动</b>${rows}</div>`;
}

export interface RenderBlockCardOpts {
  moreOpen?: boolean;
  discardExpanded?: boolean;
  sealed?: boolean;
  canMergeUp?: boolean;
}

export function renderBlockCardHtml(
  b: ComposeBlock,
  dec: ComposeDecision | undefined,
  inherited: boolean,
  selected: boolean,
  opts: RenderBlockCardOpts = {},
): string {
  const st = dec?.action || '';
  const sealed = Boolean(opts.sealed);
  const disAttr = sealed ? ' disabled' : '';

  if (st === 'discard' && !b.loc && !opts.discardExpanded) {
    const dir = dec?.direction ? `「${escHtml(dec.direction)}」` : '无方向备注';
    return (
      `<div class="ms-cm2-block ${inherited ? 'inh' : 'new'} st-discard${selected ? ' is-sel' : ''}" data-cm2-block="${escHtml(b.id)}" tabindex="-1">` +
      `<div class="ms-cm2-drop-summary">` +
      `<span class="ms-cm2-drop-info"><code class="platform-code">${escHtml(b.id)}</code>` +
      `<span class="badge fail">已丢弃</span>` +
      `<span class="ms-cm2-drop-dir">${dir}</span></span>` +
      `<span class="ms-cm2-block-ops">` +
      `<button type="button" class="btn btn-sm" data-cm2-exp="${escHtml(b.id)}">展开</button>` +
      `<button type="button" class="btn btn-sm" data-cm2-keep="${escHtml(b.id)}"${disAttr}>恢复保留</button>` +
      `</span>` +
      `</div></div>`
    );
  }

  const originBadge = b.loc
    ? '<span class="badge warn">本地未并入</span>'
    : inherited
      ? '<span class="badge running">锚继承</span>'
      : '<span class="badge queued">AI 新块</span>';

  const statusBadge = st
    ? `<span class="badge ${st === 'keep' ? 'pass' : st === 'adopt_edited' ? 'warn' : 'fail'}">${escHtml(
        (ACTION_LABELS[st] || st) + (st === 'discard' && dec?.direction ? `·${dec.direction}` : ''),
      )}</span>`
    : '';

  const ops = b.loc
    ? `${opts.canMergeUp ? `<button type="button" class="btn btn-sm" data-cm2-op="mgup ${escHtml(b.id)}">↑ 并入上块</button>` : ''}` +
      `<button type="button" class="btn btn-sm" data-cm2-edit="${escHtml(b.id)}">编辑</button>` +
      `<button type="button" class="btn btn-sm mat-del" data-cm2-op="rm ${escHtml(b.id)}">移除</button>`
    : `<div class="ms-cm2-tri" role="group" aria-label="分块裁决">` +
      `<button type="button" class="${st === 'keep' ? 'is-keep' : ''}" data-cm2-keep="${escHtml(b.id)}"${disAttr}>保留</button>` +
      `<button type="button" class="${st === 'adopt_edited' ? 'is-edit' : ''}" data-cm2-edit="${escHtml(b.id)}"${disAttr}>改写</button>` +
      `<button type="button" class="${st === 'discard' ? 'is-drop' : ''}" data-cm2-drop="${escHtml(b.id)}"${disAttr}>丢弃</button>` +
      `</div>` +
      `<button type="button" class="btn btn-ghost btn-sm" data-cm2-more="${escHtml(b.id)}" aria-label="更多操作"${disAttr}>⋯</button>` +
      (opts.moreOpen
        ? `<div class="ms-cm2-more-menu" role="menu">` +
          `<button type="button" data-cm2-op="i0 ${escHtml(b.id)}">↑ 前插本地段</button>` +
          `<button type="button" data-cm2-op="i1 ${escHtml(b.id)}">↓ 后插本地段</button>` +
          `<button type="button" data-cm2-op="sp ${escHtml(b.id)}">✂ 拆分本块</button>` +
          `<button type="button" data-cm2-op="mg ${escHtml(b.id)}">⊕ 与下块合并</button>` +
          `</div>`
        : '');

  return (
    `<div class="ms-cm2-block ${inherited ? 'inh' : 'new'}${b.loc ? ' is-loc' : ''}${st ? ` st-${escHtml(st)}` : ''}${selected ? ' is-sel' : ''}" data-cm2-block="${escHtml(b.id)}" tabindex="-1">` +
    `<div class="ms-cm2-block-head">` +
    `<code class="platform-code">${escHtml(b.id)}</code>` +
    `${originBadge}` +
    `${b.kind && b.kind !== 'para' ? `<span class="tag">${escHtml(b.kind)}</span>` : ''}` +
    `<span class="ms-cm2-bwords tnum">${(b.text ?? '').length}字</span>` +
    `${statusBadge}` +
    (st === 'discard' ? `<button type="button" class="btn btn-sm" data-cm2-col="${escHtml(b.id)}">收起</button>` : '') +
    `<span class="ms-cm2-block-ops">${ops}</span>` +
    `</div>` +
    `<div class="ms-cm2-block-body">${renderBlockMarkdown(b.text)}</div>` +
    `</div>`
  );
}

export interface BlocksController {
  render(): void;
  insertIllustration(relPath: string): void;
  hasUnsavedDraft(): boolean;
  getActiveTextarea(): HTMLTextAreaElement | null;
  handleNavKey(key: string): boolean;
  closeMenus(): void;
}

export function createBlocksController(
  host: HTMLElement,
  subbarEl: HTMLElement,
  emptyEl: HTMLElement,
  deps: BlocksControllerDeps,
): BlocksController {
  let blockFilter: BlockFilter = 'all';
  let openMoreId = '';
  const expandedDiscards = new Set<string>();
  const inFlightIds = new Set<string>();

  const getCurrentBlocks = (): { work: ComposeWorkCopy; decMap: Record<string, ComposeDecision> } | null => {
    const detail = deps.getDetail();
    const round = findRound(detail, deps.getRound());
    if (!detail || !round) return null;
    const work = mergeWorkCopy(deps.getWork(), deps.getSlug(), round);
    deps.setWork(work);
    const decMap: Record<string, ComposeDecision> = {};
    for (const d of round.decisions ?? []) decMap[d.block] = d;
    return { work, decMap };
  };

  const keepPayload = (id: string): { action: string; text?: string } => {
    const detail = deps.getDetail();
    const round = findRound(detail, deps.getRound());
    const work = deps.getWork();
    const wb = work?.list.find((b) => b.id === id);
    const orig = round?.blocks.find((b) => b.id === id);
    if (wb && orig && wb.text !== orig.text) {
      return { action: 'adopt_edited', text: wb.text };
    }
    return { action: 'keep' };
  };

  const decide = async (
    blockId: string,
    action: string,
    extra?: { text?: string; direction?: string },
  ): Promise<void> => {
    const slug = deps.getSlug();
    if (!slug || inFlightIds.has(blockId)) return;
    inFlightIds.add(blockId);
    const epoch = deps.getEpoch();
    try {
      await deps.api.decideBlock({
        slug,
        round: deps.getRound(),
        block: blockId,
        action,
        ...extra,
      });
      if (!deps.isDisposed() && epoch === deps.getEpoch()) {
        await deps.onReload(slug);
      }
    } catch (err) {
      if (!isAbortError(err)) {
        showToast(`裁决失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
    } finally {
      inFlightIds.delete(blockId);
    }
  };

  const render = (): void => {
    const detail = deps.getDetail();
    const round = findRound(detail, deps.getRound());

    if (!round || !detail) {
      deps.setWork(null);
      subbarEl.innerHTML =
        `<div class="ms-cm2-filters"><span class="ms-cm2-hint">尚未生成草稿</span></div>` +
        `<div class="ms-cm2-subbar-r"><span class="ms-cm2-bwords tnum">0 字</span></div>`;
      host.innerHTML = renderAppliedConstraintsHtml(deps.getAppliedConstraintIds?.() ?? []) + renderConflictsHtml(deps.getConflicts());
      emptyEl.hidden = false;
      return;
    }

    const ctx = getCurrentBlocks();
    if (!ctx) return;
    const { work, decMap } = ctx;
    const prevIds = prevRoundBlockIds(detail, round);
    const sealed = detail.status !== 'composing';
    const { visible, counts, totalChars } = filterBlocks(work.list, decMap, blockFilter);
    const selId = deps.getSelectedBlock();

    const filterBtns: Array<[BlockFilter, string]> = [
      ['all', `全部 ${counts.all}`],
      ['pending', `待裁决 ${counts.pending}`],
      ['keep', `已留 ${counts.keep}`],
      ['adopt_edited', `已改 ${counts.adopt_edited}`],
      ['discard', `已弃 ${counts.discard}`],
    ];
    subbarEl.innerHTML =
      `<div class="ms-cm2-filters">` +
      filterBtns
        .map(
          ([k, lbl]) =>
            `<button type="button" class="ms-cm2-fchip${blockFilter === k ? ' is-active' : ''}" data-cm2-bf="${k}">${lbl}</button>`,
        )
        .join('') +
      `</div>` +
      `<div class="ms-cm2-subbar-r">` +
      `<span class="ms-cm2-bwords tnum">第${round.n}轮 · ${totalChars.toLocaleString()} 字</span>` +
      `<button type="button" class="btn btn-sm" data-cm2-keepall="1"${counts.pending && !sealed ? '' : ' disabled'}>全部保留 (${counts.pending})</button>` +
      `</div>`;

    const bodyCards = visible.length
      ? visible
          .map((b) => {
            const idxInWork = work.list.findIndex((x) => x.id === b.id);
            const canMergeUp = Boolean(b.loc && idxInWork > 0);
            return renderBlockCardHtml(b, decMap[b.id], Boolean(prevIds[b.id]), b.id === selId, {
              moreOpen: openMoreId === b.id,
              discardExpanded: expandedDiscards.has(b.id),
              sealed,
              canMergeUp,
            });
          })
          .join('')
      : `<p class="ms-cm2-hint" style="text-align:center;padding:32px 0">当前筛选下暂无分块。</p>`;

    host.innerHTML =
      `<div class="ms-cm2-stream-inner">` +
      renderAppliedConstraintsHtml(deps.getAppliedConstraintIds?.() ?? []) +
      renderConflictsHtml(deps.getConflicts()) +
      (work.locN
        ? `<p class="ms-cm2-loc-note">本地新增/拆分段 ${work.locN} 个（切会话/刷新轮次受保护，采纳入稿前请点「↑ 并入上块」）</p>`
        : '') +
      bodyCards +
      `</div>`;
    emptyEl.hidden = true;
  };

  const openInlineEdit = (id: string): void => {
    const work = deps.getWork();
    const b = work?.list.find((x) => x.id === id);
    const card = host.querySelector<HTMLElement>(`[data-cm2-block="${CSS.escape(id)}"]`);
    const body = card?.querySelector<HTMLElement>('.ms-cm2-block-body');
    if (!b || !body) return;
    const rows = Math.max(4, Math.min(16, Math.ceil((b.text || '').length / 44) + 1));
    body.innerHTML =
      `<textarea class="input ms-cm2-edit-area" rows="${rows}"></textarea>` +
      `<div class="ms-cm2-edit-foot">` +
      `<span class="ms-cm2-hint">⌘⏎ / Ctrl+S 保存裁决 · Esc 取消</span>` +
      `<span class="action-row" style="gap:6px">` +
      `<button type="button" class="btn btn-sm" data-cm2-cancel="1">取消</button>` +
      `<button type="button" class="btn btn-primary btn-sm" data-cm2-save="${escHtml(id)}">保存裁决</button>` +
      `</span></div>`;
    const ta = body.querySelector<HTMLTextAreaElement>('textarea');
    if (ta) {
      ta.value = b.text;
      ta.focus({ preventScroll: true });
    }
  };

  const saveInlineEdit = (id: string, ta: HTMLTextAreaElement): void => {
    const work = deps.getWork();
    const blk = work?.list.find((x) => x.id === id);
    if (!blk) return;
    blk.text = ta.value;
    if (blk.loc) {
      render();
      showToast('本地段已暂存（可点「↑ 并入上块」落盘）', 'info');
    } else {
      void decide(id, 'adopt_edited', { text: ta.value });
    }
  };

  const openDropRow = (bid: string): void => {
    const card = host.querySelector<HTMLElement>(`[data-cm2-block="${CSS.escape(bid)}"]`);
    if (card && !card.querySelector('.ms-cm2-drop-row')) {
      const row = document.createElement('div');
      row.className = 'ms-cm2-drop-row';
      row.innerHTML =
        `<input class="input" placeholder="丢弃方向备注（喂下轮 prompt）：为何弃/往哪改…">` +
        `<button type="button" class="btn btn-danger btn-sm" data-cm2-dropok="${escHtml(bid)}">确认丢弃</button>` +
        `<button type="button" class="btn btn-sm" data-cm2-dropno="1">取消</button>`;
      card.appendChild(row);
      const inp = row.querySelector<HTMLInputElement>('input');
      inp?.focus({ preventScroll: true });
      inp?.addEventListener('keydown', (e) => {
        if (!e.isComposing && e.key === 'Enter') {
          e.preventDefault();
          void decide(bid, 'discard', { direction: inp.value.trim() });
        } else if (e.key === 'Escape') {
          row.remove();
        }
      });
    }
  };

  const onKeepAll = async (btn: HTMLButtonElement): Promise<void> => {
    const slug = deps.getSlug();
    const epoch = deps.getEpoch();
    const ctx = getCurrentBlocks();
    if (!slug || !ctx) return;
    const ids = ctx.work.list.filter((b) => !b.loc && !ctx.decMap[b.id]).map((b) => b.id);
    if (!ids.length) {
      showToast('没有未裁决的块', 'info');
      return;
    }
    btn.disabled = true;
    let errCount = 0;
    for (let i = 0; i < ids.length; i += 1) {
      if (deps.isDisposed() || epoch !== deps.getEpoch()) return;
      btn.textContent = `保留中 ${i + 1}/${ids.length}`;
      try {
        const body = keepPayload(ids[i]);
        await deps.api.decideBlock({
          slug,
          round: deps.getRound(),
          block: ids[i],
          ...body,
        });
      } catch {
        errCount += 1;
      }
    }
    if (!deps.isDisposed() && epoch === deps.getEpoch()) {
      await deps.onReload(slug);
      showToast(
        errCount ? `全部保留完成，${errCount} 块失败` : `已保留 ${ids.length} 块`,
        errCount ? 'info' : 'ok',
      );
    }
  };

  subbarEl.addEventListener('click', (ev) => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    const bf = t.closest<HTMLElement>('[data-cm2-bf]');
    if (bf) {
      blockFilter = (bf.getAttribute('data-cm2-bf') || 'all') as BlockFilter;
      render();
      return;
    }
    const ka = t.closest<HTMLButtonElement>('[data-cm2-keepall]');
    if (ka && !ka.disabled) void onKeepAll(ka);
  });

  host.addEventListener('keydown', (ev) => {
    const ta = (ev.target as HTMLElement | null)?.closest<HTMLTextAreaElement>('.ms-cm2-edit-area');
    if (!ta) return;
    if (ev.key === 'Escape') {
      ev.preventDefault();
      render();
      return;
    }
    if (!ev.isComposing && (ev.metaKey || ev.ctrlKey) && (ev.key === 'Enter' || ev.key.toLowerCase() === 's')) {
      ev.preventDefault();
      const bid = ta.closest<HTMLElement>('[data-cm2-block]')?.getAttribute('data-cm2-block') || '';
      if (bid) saveInlineEdit(bid, ta);
    }
  });

  host.addEventListener('click', (ev) => {
    const target = ev.target as HTMLElement | null;
    if (!target) return;

    const blockEl = target.closest<HTMLElement>('[data-cm2-block]');
    if (blockEl) {
      const bid = blockEl.getAttribute('data-cm2-block') || '';
      if (bid && bid !== deps.getSelectedBlock()) {
        deps.setSelectedBlock(bid);
        host.querySelectorAll('.ms-cm2-block.is-sel').forEach((el) => el.classList.remove('is-sel'));
        blockEl.classList.add('is-sel');
      }
    }

    const moreBtn = target.closest<HTMLElement>('[data-cm2-more]');
    if (moreBtn) {
      ev.stopPropagation();
      const bid = moreBtn.getAttribute('data-cm2-more') || '';
      openMoreId = openMoreId === bid ? '' : bid;
      render();
      return;
    }
    if (openMoreId && !target.closest('.ms-cm2-more-menu')) {
      openMoreId = '';
    }

    const expBtn = target.closest<HTMLElement>('[data-cm2-exp]');
    if (expBtn) {
      expandedDiscards.add(expBtn.getAttribute('data-cm2-exp') || '');
      render();
      return;
    }
    const colBtn = target.closest<HTMLElement>('[data-cm2-col]');
    if (colBtn) {
      expandedDiscards.delete(colBtn.getAttribute('data-cm2-col') || '');
      render();
      return;
    }

    const keepBtn = target.closest<HTMLElement>('[data-cm2-keep]');
    if (keepBtn) {
      const bid = keepBtn.getAttribute('data-cm2-keep') || '';
      if (bid) {
        const payload = keepPayload(bid);
        void decide(bid, payload.action, payload.text !== undefined ? { text: payload.text } : undefined);
      }
      return;
    }

    const editBtn = target.closest<HTMLElement>('[data-cm2-edit]');
    if (editBtn) {
      const bid = editBtn.getAttribute('data-cm2-edit') || '';
      if (bid) openInlineEdit(bid);
      return;
    }

    const saveBtn = target.closest<HTMLElement>('[data-cm2-save]');
    if (saveBtn) {
      const bid = saveBtn.getAttribute('data-cm2-save') || '';
      const card = saveBtn.closest<HTMLElement>('[data-cm2-block]');
      const ta = card?.querySelector<HTMLTextAreaElement>('textarea');
      if (bid && ta) saveInlineEdit(bid, ta);
      return;
    }

    if (target.closest('[data-cm2-cancel]')) {
      render();
      return;
    }

    const dropBtn = target.closest<HTMLElement>('[data-cm2-drop]');
    if (dropBtn) {
      const bid = dropBtn.getAttribute('data-cm2-drop') || '';
      if (bid) openDropRow(bid);
      return;
    }

    if (target.closest('[data-cm2-dropno]')) {
      target.closest('.ms-cm2-drop-row')?.remove();
      return;
    }

    const dropOk = target.closest<HTMLElement>('[data-cm2-dropok]');
    if (dropOk) {
      const bid = dropOk.getAttribute('data-cm2-dropok') || '';
      const input = dropOk.parentElement?.querySelector<HTMLInputElement>('input');
      if (bid) void decide(bid, 'discard', { direction: (input?.value || '').trim() });
      return;
    }

    const opBtn = target.closest<HTMLElement>('[data-cm2-op]');
    if (opBtn) {
      const [op, bid] = (opBtn.getAttribute('data-cm2-op') || '').split(' ');
      const work = deps.getWork();
      if (!work || !bid) return;
      const idx = work.list.findIndex((b) => b.id === bid);
      if (idx < 0) return;
      openMoreId = '';

      if (op === 'i0' || op === 'i1') {
        work.seq += 1;
        const locId = `loc-${work.seq}`;
        work.list.splice(op === 'i1' ? idx + 1 : idx, 0, {
          id: locId,
          kind: 'para',
          text: '',
          loc: true,
        });
        work.locN += 1;
        deps.setSelectedBlock(locId);
        render();
        openInlineEdit(locId);
      } else if (op === 'sp') {
        const blk = work.list[idx];
        const t = blk.text || '';
        if (t.length < 10) {
          showToast('正文过短', 'info');
          return;
        }
        let cut = t.indexOf('\n\n', Math.floor(t.length / 3));
        if (cut < 0) cut = Math.floor(t.length / 2);
        blk.text = t.slice(0, cut);
        work.seq += 1;
        work.list.splice(idx + 1, 0, {
          id: `loc-${work.seq}`,
          kind: blk.kind,
          text: t.slice(cut).replace(/^\n+/, ''),
          loc: true,
        });
        work.locN += 1;
        render();
        void decide(bid, 'adopt_edited', { text: blk.text });
      } else if (op === 'mg') {
        const blk = work.list[idx];
        const next = work.list[idx + 1];
        if (!next) {
          showToast('没有下块可合并', 'info');
          return;
        }
        blk.text = `${blk.text || ''}${blk.text && next.text ? '\n\n' : ''}${next.text || ''}`;
        const nextIsLoc = Boolean(next.loc);
        work.list.splice(idx + 1, 1);
        if (nextIsLoc) work.locN -= 1;
        render();
        void decide(bid, 'adopt_edited', { text: blk.text });
        if (!nextIsLoc) void decide(next.id, 'discard', { direction: '已并入上块' });
      } else if (op === 'mgup' && work.list[idx].loc && idx > 0) {
        const prev = work.list[idx - 1];
        const cur = work.list[idx];
        prev.text = `${prev.text || ''}${prev.text && cur.text ? '\n\n' : ''}${cur.text || ''}`;
        work.list.splice(idx, 1);
        work.locN -= 1;
        deps.setSelectedBlock(prev.id);
        render();
        if (!prev.loc) void decide(prev.id, 'adopt_edited', { text: prev.text });
      } else if (op === 'rm' && work.list[idx].loc) {
        work.list.splice(idx, 1);
        work.locN -= 1;
        render();
      }
    }
  });

  return {
    render,
    insertIllustration(relPath: string): void {
      const ctx = getCurrentBlocks();
      if (!ctx || !ctx.work.list.length) return;
      const sel = deps.getSelectedBlock();
      let idx = ctx.work.list.findIndex((b) => b.id === sel);
      if (idx < 0) idx = ctx.work.list.length - 1;
      const target = ctx.work.list[idx];
      target.text = `${String(target.text || '').replace(/\s+$/, '')}\n\n![](${relPath})`;
      deps.setSelectedBlock(target.id);
      render();
      host.querySelector<HTMLElement>(`[data-cm2-block="${CSS.escape(target.id)}"]`)?.scrollIntoView({
        block: 'nearest',
      });
    },
    hasUnsavedDraft(): boolean {
      const work = deps.getWork();
      return Boolean((work && work.locN > 0) || host.querySelector('.ms-cm2-edit-area'));
    },
    getActiveTextarea(): HTMLTextAreaElement | null {
      return host.querySelector<HTMLTextAreaElement>('.ms-cm2-edit-area');
    },
    closeMenus(): void {
      if (openMoreId) {
        openMoreId = '';
        render();
      }
    },
    handleNavKey(key: string): boolean {
      const ctx = getCurrentBlocks();
      if (!ctx || !ctx.work.list.length) return false;
      const ids = ctx.work.list.map((b) => b.id);
      const curId = deps.getSelectedBlock() || ids[0];
      const curIdx = Math.max(0, ids.indexOf(curId));
      const detail = deps.getDetail();
      const sealed = detail?.status !== 'composing';

      if (key === 'j' || key === 'J' || key === 'ArrowDown') {
        const nextId = ids[Math.min(ids.length - 1, curIdx + 1)];
        deps.setSelectedBlock(nextId);
        render();
        host.querySelector<HTMLElement>(`[data-cm2-block="${CSS.escape(nextId)}"]`)?.scrollIntoView({
          block: 'nearest',
        });
        return true;
      }
      if (key === 'k' || key === 'K' || key === 'ArrowUp') {
        const prevId = ids[Math.max(0, curIdx - 1)];
        deps.setSelectedBlock(prevId);
        render();
        host.querySelector<HTMLElement>(`[data-cm2-block="${CSS.escape(prevId)}"]`)?.scrollIntoView({
          block: 'nearest',
        });
        return true;
      }
      if (sealed) return false;
      const blk = ctx.work.list.find((b) => b.id === curId);
      if (!blk || blk.loc) return false;
      if (key === '1') {
        const payload = keepPayload(curId);
        void decide(curId, payload.action, payload.text !== undefined ? { text: payload.text } : undefined);
        return true;
      }
      if (key === '2' || key === 'e' || key === 'E') {
        deps.setSelectedBlock(curId);
        openInlineEdit(curId);
        return true;
      }
      if (key === '3' || key === 'd' || key === 'D') {
        deps.setSelectedBlock(curId);
        openDropRow(curId);
        return true;
      }
      return false;
    },
  };
}
