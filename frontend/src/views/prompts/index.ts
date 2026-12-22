/**
 * `#prompts`（提示词中心）现代化 TypeScript 入口视图。
 *
 * 纯渲染模板已拆分至 `renderers.ts`，AI 助手与 MG 面板桥接拆分至 `copilot_pane.ts`。
 */

import './prompts.css';
import { askDialogConfirm } from '../../core/dialogs';
import { escHtml, showToast } from '../../core/dom';
import {
  defaultPromptsApi,
  type PromptCopilotCandidate,
  type PromptDetailResponse,
  type PromptListItem,
  type PromptsApiClient,
} from './api';
import { mountMgPreviewPanel, runCopilotRequest, type LegacyMgWindow } from './copilot_pane';
import { openPromptsIoModal } from './io_modal';
import {
  PROMPTS_SHELL_HTML,
  renderCopilotOutHtml,
  renderListHtml,
  renderMetaTabHtml,
  renderProfileOptionsHtml,
  renderSlotsHtml,
  renderTagsHtml,
} from './renderers';
import {
  currentVersion,
  extractAllTags,
  extractMediaProfiles,
  extractSlots,
  isFormDirty,
  parsePromptsHash,
  parseTags,
  PM_ORIGIN,
  renderSlotPreview,
  snapshotFromRecord,
  type MediaProfileOption,
  type PromptFormSnapshot,
} from './store';

export interface PromptsViewController {
  refresh(force?: boolean): Promise<void>;
  destroy(): void;
}

let activeController: PromptsViewController | null = null;

function confirmDialog(title: string, message: string, confirmText = '确认'): Promise<boolean> {
  return askDialogConfirm({ title, message, confirmText });
}

export function mountPromptsView(
  api: PromptsApiClient = defaultPromptsApi,
): PromptsViewController | null {
  if (typeof document === 'undefined') return null;
  const host = document.getElementById('view-prompts');
  if (!host) return null;

  if (activeController) {
    void activeController.refresh(false);
    return activeController;
  }

  const legacyHidden: HTMLElement[] = [];
  for (const child of Array.from(host.children)) {
    const el = child as HTMLElement;
    if (el.classList.contains('amb') || el.classList.contains('ms-pm2')) continue;
    el.classList.add('ms-pm2-legacy-hidden');
    legacyHidden.push(el);
  }

  const root = document.createElement('div');
  root.className = 'ms-pm2';
  root.innerHTML = PROMPTS_SHELL_HTML;
  host.appendChild(root);

  const q = <T extends HTMLElement>(sel: string): T | null => root.querySelector<T>(sel);

  let items: PromptListItem[] = [];
  let allTagSource: PromptListItem[] = [];
  let activeId = '';
  let activeDetail: PromptDetailResponse | null = null;
  let baseline: PromptFormSnapshot = snapshotFromRecord(null);
  let dirty = false;
  let adoptedFromAi = false;
  let filterMode: 'all' | 'starred' | 'image' | 'video' = 'all';
  let activeTag = '';
  let searchQuery = '';
  let metaTab: 'versions' | 'stats' = 'versions';
  let slotValues: Record<string, string> = {};
  let profiles: MediaProfileOption[] = [];
  let defaultProfileId = '';
  let restoreLock = false;
  let cpMode: 'compose' | 'refine' = 'compose';
  let cpLang: 'zh' | 'en' = 'zh';
  let cpCandidates: PromptCopilotCandidate[] = [];
  let cpCritique: string[] = [];
  let cpRefineOriginId = '';
  let listAbort: AbortController | null = null;
  let detailAbort: AbortController | null = null;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let loaded = false;

  function readForm(): PromptFormSnapshot {
    return {
      title: q<HTMLInputElement>('[data-pm-f-title]')?.value ?? '',
      body: q<HTMLTextAreaElement>('[data-pm-f-body]')?.value ?? '',
      negative: q<HTMLTextAreaElement>('[data-pm-f-neg]')?.value ?? '',
      tags: parseTags(q<HTMLInputElement>('[data-pm-f-tags]')?.value ?? ''),
      notes: q<HTMLInputElement>('[data-pm-f-notes]')?.value ?? '',
      size: q<HTMLSelectElement>('[data-pm-f-size]')?.value ?? '',
      profile: q<HTMLSelectElement>('[data-pm-f-profile]')?.value ?? '',
    };
  }

  function writeForm(snap: PromptFormSnapshot): void {
    const t = q<HTMLInputElement>('[data-pm-f-title]');
    const b = q<HTMLTextAreaElement>('[data-pm-f-body]');
    const n = q<HTMLTextAreaElement>('[data-pm-f-neg]');
    const tg = q<HTMLInputElement>('[data-pm-f-tags]');
    const nt = q<HTMLInputElement>('[data-pm-f-notes]');
    const sz = q<HTMLSelectElement>('[data-pm-f-size]');
    const pf = q<HTMLSelectElement>('[data-pm-f-profile]');
    if (t) t.value = snap.title;
    if (b) b.value = snap.body;
    if (n) n.value = snap.negative;
    if (tg) tg.value = snap.tags.join(', ');
    if (nt) nt.value = snap.notes;
    if (sz) sz.value = snap.size;
    if (pf) {
      if (snap.profile && !Array.from(pf.options).some((o) => o.value === snap.profile)) {
        const opt = document.createElement('option');
        opt.value = snap.profile;
        opt.textContent = `${snap.profile}（自定义）`;
        pf.appendChild(opt);
      }
      pf.value = snap.profile;
    }
    baseline = { ...snap, tags: [...snap.tags] };
    syncDirty();
  }

  function syncDirty(): void {
    dirty = isFormDirty(readForm(), baseline);
    const badge = q<HTMLElement>('[data-pm-dirty]');
    if (badge) badge.hidden = !dirty;
  }

  function renderProfileSelect(): void {
    const sel = q<HTMLSelectElement>('[data-pm-f-profile]');
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = renderProfileOptionsHtml(profiles, defaultProfileId);
    if (prev && Array.from(sel.options).some((o) => o.value === prev)) sel.value = prev;
  }

  function renderTags(): void {
    const box = q<HTMLElement>('[data-pm-tags]');
    if (box) box.innerHTML = renderTagsHtml(extractAllTags(allTagSource), activeTag);
  }

  function renderList(): void {
    const box = q<HTMLElement>('[data-pm-list]');
    if (box) box.innerHTML = renderListHtml(items, activeId);
  }

  function renderEditorChrome(): void {
    const rec = activeDetail?.record ?? null;
    const heading = q<HTMLElement>('[data-pm-ed-heading]');
    const origBadge = q<HTMLElement>('[data-pm-origin]');
    const starBtn = q<HTMLButtonElement>('[data-pm-ed-star]');
    const delBtn = q<HTMLButtonElement>('[data-pm-delete]');
    const negHint = q<HTMLElement>('[data-pm-neg-hint]');
    const metaCard = q<HTMLElement>('[data-pm-meta-card]');

    if (heading) heading.textContent = rec ? `编辑：${rec.title || '未命名'} (v${currentVersion(rec)?.v ?? 1})` : '新建提示词';
    if (origBadge) {
      const origin = rec?.source?.origin || '';
      origBadge.textContent = origin ? (PM_ORIGIN[origin] || origin) : '';
      origBadge.hidden = !origin;
    }
    if (starBtn) {
      starBtn.hidden = !rec;
      if (rec) starBtn.textContent = rec.starred ? '★ 已收藏' : '☆ 收藏';
    }
    if (delBtn) delBtn.hidden = !rec;
    if (negHint) {
      const policy = activeDetail?.negative_policy;
      const show = Boolean(policy && policy.send === false);
      negHint.textContent = show ? (policy?.hint || '当前所选媒体档案不支持负向提示词，生成时将自动忽略。') : '';
      negHint.hidden = !show;
    }
    if (metaCard) metaCard.hidden = !rec;
  }

  function renderMetaTab(): void {
    const body = q<HTMLElement>('[data-pm-tab-body]');
    const rec = activeDetail?.record ?? null;
    if (!body || !rec) return;
    root.querySelectorAll<HTMLButtonElement>('[data-pm-tab]').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.pmTab === metaTab);
    });
    body.innerHTML = renderMetaTabHtml(rec, metaTab);
  }

  function updatePreviewBox(): { missing: string[]; plainText: string } {
    const body = q<HTMLTextAreaElement>('[data-pm-f-body]')?.value ?? '';
    const { html, missing } = renderSlotPreview(body, slotValues, escHtml);
    const box = q<HTMLElement>('[data-pm-preview]');
    if (box) box.innerHTML = html || '<span class="action-hint">正文为空</span>';
    const plainText = body.replace(/\{\{([^{}]+)\}\}/g, (raw, k: string) => {
      const name = k.trim();
      if (!name) return raw;
      return (slotValues[name] ?? '').trim() || raw;
    });
    return { missing, plainText };
  }

  function renderUsePanel(focusFirstMissing = false): void {
    const form = readForm();
    const rec = activeDetail?.record ?? null;
    const slots = extractSlots(form.body);
    const modelEl = q<HTMLElement>('[data-pm-use-model]');
    if (modelEl) {
      const found = profiles.find((p) => p.id === (form.profile || defaultProfileId));
      modelEl.textContent = found ? `${found.label}${found.model ? ` (${found.model})` : ''}` : '';
    }
    const slotBox = q<HTMLElement>('[data-pm-slots]');
    if (slotBox) slotBox.innerHTML = renderSlotsHtml(slots, rec?.slots ?? {}, slotValues);
    updatePreviewBox();
    if (focusFirstMissing && slots.length) {
      const firstEmpty = slots.find((k) => !(slotValues[k] ?? '').trim());
      if (firstEmpty) {
        const inp = root.querySelector<HTMLElement>(`[data-pm-slot-in="${CSS.escape(firstEmpty)}"]`);
        if (inp) { inp.scrollIntoView({ behavior: 'smooth', block: 'center' }); inp.focus(); }
      }
    }
  }

  function renderCopilot(): void {
    root.querySelectorAll<HTMLButtonElement>('[data-pm-cp-mode]').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.pmCpMode === cpMode);
    });
    root.querySelectorAll<HTMLButtonElement>('[data-pm-cp-lang]').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.pmCpLang === cpLang);
    });
    const inp = q<HTMLTextAreaElement>('[data-pm-cp-input]');
    if (inp) {
      inp.placeholder = cpMode === 'compose'
        ? '描述你想要的画面创意或主题，AI 为你起草多个版本…'
        : '输入修改意见（如：更偏胶片暖色调、减少文字元素），基于当前正文润色…';
    }
    const rerollBtn = q<HTMLButtonElement>('[data-pm-cp-reroll]');
    if (rerollBtn) rerollBtn.hidden = !cpCandidates.length;
    const out = q<HTMLElement>('[data-pm-cp-out]');
    if (out) out.innerHTML = renderCopilotOutHtml(cpCandidates, cpCritique);
  }

  function clearStaleRefineIfNeeded(nextId: string): void {
    if (cpMode === 'refine' && cpRefineOriginId && cpRefineOriginId !== nextId) {
      cpCandidates = [];
      cpCritique = [];
      cpRefineOriginId = '';
      renderCopilot();
    }
  }

  const guardUnsaved = (): Promise<boolean> =>
    dirty ? confirmDialog('未保存的更改', '当前编辑器有未保存修改，确定放弃并切换吗？', '放弃更改') : Promise.resolve(true);

  function hideMgHost(): void {
    const mgHost = q<HTMLElement>('[data-pm-mg-host]');
    if (mgHost) { mgHost.hidden = true; mgHost.innerHTML = ''; }
  }

  async function selectRecord(id: string, focusUseSlot = false): Promise<void> {
    if (id === activeId && activeDetail) {
      if (focusUseSlot) renderUsePanel(true);
      return;
    }
    detailAbort?.abort();
    detailAbort = new AbortController();
    const signal = detailAbort.signal;
    try {
      const detail = await api.get(id, { signal });
      if (signal.aborted) return;
      clearStaleRefineIfNeeded(id);
      activeId = id;
      activeDetail = detail;
      adoptedFromAi = false;
      slotValues = {};
      hideMgHost();
      writeForm(snapshotFromRecord(detail.record));
      renderList();
      renderEditorChrome();
      renderMetaTab();
      renderUsePanel(focusUseSlot);
    } catch (err) {
      if (!signal.aborted) showToast(`加载提示词详情失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }

  function enterNewDraft(): void {
    clearStaleRefineIfNeeded('');
    activeId = '';
    activeDetail = null;
    adoptedFromAi = false;
    slotValues = {};
    hideMgHost();
    writeForm(snapshotFromRecord(null));
    renderList();
    renderEditorChrome();
    renderUsePanel(false);
    q<HTMLInputElement>('[data-pm-f-title]')?.focus();
  }

  async function fetchList(keepSelection = true): Promise<void> {
    listAbort?.abort();
    listAbort = new AbortController();
    const signal = listAbort.signal;
    const query = {
      kind: filterMode === 'image' || filterMode === 'video' ? filterMode : undefined,
      starred: filterMode === 'starred' ? true : undefined,
      tag: activeTag || undefined,
      q: searchQuery || undefined,
    };
    try {
      const list = await api.list(query, { signal });
      if (signal.aborted) return;
      items = list;
      if ((!query.kind && !query.starred && !query.tag && !query.q) || !allTagSource.length) {
        allTagSource = list;
      }
      renderTags();
      renderList();
      if (!keepSelection && items.length && !activeId) await selectRecord(items[0].id, false);
    } catch (err) {
      if (!signal.aborted) showToast(`加载提示词列表失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }

  async function loadProfiles(): Promise<void> {
    const w = window as unknown as LegacyMgWindow;
    let settings = w.state?.settings ?? null;
    if (!settings) {
      try { settings = await api.getSettings(); } catch { settings = null; }
    }
    const extracted = extractMediaProfiles(settings);
    profiles = extracted.profiles;
    defaultProfileId = extracted.defaultId;
    renderProfileSelect();
  }

  async function handleSave(): Promise<void> {
    const form = readForm();
    if (!form.title.trim()) { showToast('请先填写标题', 'err'); q<HTMLInputElement>('[data-pm-f-title]')?.focus(); return; }
    if (!form.body.trim()) { showToast('请先填写提示词正文', 'err'); q<HTMLTextAreaElement>('[data-pm-f-body]')?.focus(); return; }
    const saveBtn = q<HTMLButtonElement>('[data-pm-save]');
    if (saveBtn) saveBtn.disabled = true;
    const params: { size?: string; profile?: string } = {};
    if (form.size) params.size = form.size;
    if (form.profile) params.profile = form.profile;
    try {
      const res = await api.save({
        id: activeId || undefined,
        message: activeId ? '手动修改' : undefined,
        origin: !activeId && adoptedFromAi ? 'ai' : undefined,
        title: form.title.trim(),
        body: form.body,
        negative: form.negative,
        tags: form.tags,
        notes: form.notes,
        params,
      });
      adoptedFromAi = false;
      showToast(`已保存为 v${res.version}${res.evicted ? `（已自动清理 ${res.evicted} 条过旧版本）` : ''}`, 'ok');
      activeId = res.id;
      await fetchList(true);
      await selectRecord(res.id, false);
    } catch (err) {
      showToast(`保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (saveBtn) saveBtn.disabled = false;
    }
  }

  async function handleDelete(): Promise<void> {
    if (!activeId) return;
    const title = activeDetail?.record?.title || activeId;
    if (!(await confirmDialog('删除提示词', `确定永久删除「${title}」及其全部版本历史吗？`, '删除'))) return;
    try {
      await api.remove(activeId);
      showToast('已删除提示词', 'ok');
      activeId = '';
      activeDetail = null;
      await fetchList(false);
      if (!activeId) enterNewDraft();
    } catch (err) {
      showToast(`删除失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }

  async function handleStarToggle(id: string, nextStarred: boolean): Promise<void> {
    try {
      await api.star(id, nextStarred);
      items = items.map((it) => (it.id === id ? { ...it, starred: nextStarred } : it));
      if (activeDetail && activeDetail.record.id === id) {
        activeDetail = { ...activeDetail, record: { ...activeDetail.record, starred: nextStarred } };
      }
      renderList();
      renderEditorChrome();
    } catch (err) {
      showToast(`星标更新失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }

  async function handleRestore(version: number): Promise<void> {
    if (!activeId || restoreLock) return;
    restoreLock = true;
    setTimeout(() => { restoreLock = false; }, 400);
    if (!(await confirmDialog('回滚版本', `确定将提示词回滚到 v${version}（会生成一个新版本）吗？`, '确认回滚'))) return;
    try {
      const res = await api.restore(activeId, version);
      showToast(`已回滚并生成 v${res.version}`, 'ok');
      if (Array.isArray(res.warnings) && res.warnings.length) showToast(res.warnings.join('；'), 'info');
      await fetchList(true);
      await selectRecord(activeId, false);
    } catch (err) {
      showToast(`回滚失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }

  async function handleGeneratePreview(): Promise<void> {
    const { missing } = updatePreviewBox();
    root.querySelectorAll('[data-pm-slot-in]').forEach((el) => el.removeAttribute('aria-invalid'));
    if (missing.length > 0) {
      for (const name of missing) root.querySelector<HTMLElement>(`[data-pm-slot-in="${CSS.escape(name)}"]`)?.setAttribute('aria-invalid', 'true');
      root.querySelector<HTMLElement>(`[data-pm-slot-in="${CSS.escape(missing[0])}"]`)?.focus();
      showToast(`请先填写必填槽位：${missing.join('、')}`, 'err');
      return;
    }
    if (!activeId) { showToast('请先保存提示词后再发起预览生成', 'info'); return; }
    const mgHost = q<HTMLElement>('[data-pm-mg-host]');
    if (!mgHost) return;
    await mountMgPreviewPanel({
      mgHost,
      activeId,
      slotValues,
      genBtn: q<HTMLButtonElement>('[data-pm-gen]'),
      onGen: () => { void selectRecord(activeId, false); },
      onAdopt: () => { void selectRecord(activeId, false); void fetchList(true); },
      onClose: hideMgHost,
    });
  }

  async function handleCopilot(reroll: boolean): Promise<void> {
    const text = q<HTMLTextAreaElement>('[data-pm-cp-input]')?.value.trim() ?? '';
    const form = readForm();
    if (cpMode === 'compose' && !text) { showToast('请先输入创意想法', 'err'); q<HTMLTextAreaElement>('[data-pm-cp-input]')?.focus(); return; }
    if (cpMode === 'refine' && !form.body.trim()) { showToast('润色模式需要编辑器内有正文内容', 'err'); return; }
    const runBtn = q<HTMLButtonElement>('[data-pm-cp-run]');
    const rrBtn = q<HTMLButtonElement>('[data-pm-cp-reroll]');
    if (runBtn) runBtn.disabled = true;
    if (rrBtn) rrBtn.disabled = true;
    try {
      const out = await runCopilotRequest(api, { mode: cpMode, lang: cpLang, inputText: text, body: form.body, profile: form.profile, reroll });
      cpCandidates = out.candidates;
      cpCritique = out.critique;
      cpRefineOriginId = cpMode === 'refine' ? activeId : '';
      renderCopilot();
      if (!cpCandidates.length) showToast('AI 未返回可用候选，请调整描述重试', 'info');
    } catch (err) {
      showToast(`AI 助手调用失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (runBtn) runBtn.disabled = false;
      if (rrBtn) rrBtn.disabled = false;
    }
  }

  function applyHashParams(): Promise<void> {
    const hp = parsePromptsHash(window.location.hash);
    if (hp.q && hp.q !== searchQuery) {
      searchQuery = hp.q;
      const s = q<HTMLInputElement>('[data-pm-search]');
      if (s) s.value = searchQuery;
    }
    if (hp.promptId) return selectRecord(hp.promptId, true);
    if (hp.pickId) return selectRecord(hp.pickId, false);
    return Promise.resolve();
  }

  async function refresh(force = true): Promise<void> {
    if (loaded && !force) { await applyHashParams(); return; }
    await loadProfiles();
    const hp = parsePromptsHash(window.location.hash);
    if (hp.q) {
      searchQuery = hp.q;
      const s = q<HTMLInputElement>('[data-pm-search]');
      if (s) s.value = searchQuery;
    }
    await fetchList(Boolean(hp.promptId || hp.pickId || activeId));
    loaded = true;
    await applyHashParams();
    if (!activeId && items.length) await selectRecord(items[0].id, false);
    else if (!activeId) { renderEditorChrome(); renderUsePanel(false); }
  }

  const onClick = (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement;
    if (target.closest('[data-pm-new]')) { void guardUnsaved().then((ok) => { if (ok) enterNewDraft(); }); return; }
    if (target.closest('[data-pm-io]')) {
      openPromptsIoModal({ api, existingIds: new Set(items.map((x) => x.id)), onChanged: async () => { await fetchList(true); } });
      return;
    }
    const filterBtn = target.closest<HTMLButtonElement>('[data-pm-filter]');
    if (filterBtn) {
      filterMode = (filterBtn.dataset.pmFilter as typeof filterMode) || 'all';
      root.querySelectorAll<HTMLButtonElement>('[data-pm-filter]').forEach((b) => b.classList.toggle('is-active', b.dataset.pmFilter === filterMode));
      void fetchList(true);
      return;
    }
    const tagBtn = target.closest<HTMLButtonElement>('[data-pm-tag]');
    if (tagBtn) { const t = tagBtn.dataset.pmTag || ''; activeTag = activeTag === t ? '' : t; void fetchList(true); return; }
    const starBtn = target.closest<HTMLButtonElement>('[data-pm-star-id]');
    if (starBtn) {
      ev.stopPropagation();
      const id = starBtn.dataset.pmStarId || '';
      const found = items.find((x) => x.id === id);
      if (id && found) void handleStarToggle(id, !found.starred);
      return;
    }
    const itemCard = target.closest<HTMLElement>('[data-pm-id]');
    if (itemCard) {
      const id = itemCard.dataset.pmId || '';
      if (id && id !== activeId) void guardUnsaved().then((ok) => { if (ok) void selectRecord(id, false); });
      return;
    }
    if (target.closest('[data-pm-ed-star]') && activeDetail) { void handleStarToggle(activeDetail.record.id, !activeDetail.record.starred); return; }
    if (target.closest('[data-pm-save]')) { void handleSave(); return; }
    if (target.closest('[data-pm-delete]')) { void handleDelete(); return; }
    const tabBtn = target.closest<HTMLButtonElement>('[data-pm-tab]');
    if (tabBtn) { metaTab = tabBtn.dataset.pmTab === 'stats' ? 'stats' : 'versions'; renderMetaTab(); return; }
    const restoreBtn = target.closest<HTMLButtonElement>('[data-pm-restore]');
    if (restoreBtn) { const v = Number(restoreBtn.dataset.pmRestore); if (Number.isFinite(v) && v > 0) void handleRestore(v); return; }
    if (target.closest('[data-pm-gen]')) { void handleGeneratePreview(); return; }
    if (target.closest('[data-pm-copy]')) {
      const { plainText } = updatePreviewBox();
      if (!plainText.trim()) { showToast('正文为空，无可复制内容', 'info'); return; }
      if (navigator.clipboard?.writeText) {
        void navigator.clipboard.writeText(plainText).then(() => showToast('已复制渲染后的提示词', 'ok')).catch(() => showToast('复制失败，请手动选中复制', 'err'));
      } else { showToast('当前环境不支持剪贴板 API', 'err'); }
      return;
    }
    const cpModeBtn = target.closest<HTMLButtonElement>('[data-pm-cp-mode]');
    if (cpModeBtn) { cpMode = cpModeBtn.dataset.pmCpMode === 'refine' ? 'refine' : 'compose'; renderCopilot(); return; }
    const cpLangBtn = target.closest<HTMLButtonElement>('[data-pm-cp-lang]');
    if (cpLangBtn) { cpLang = cpLangBtn.dataset.pmCpLang === 'en' ? 'en' : 'zh'; renderCopilot(); return; }
    if (target.closest('[data-pm-cp-run]')) { void handleCopilot(false); return; }
    if (target.closest('[data-pm-cp-reroll]')) { void handleCopilot(true); return; }
    const adoptBtn = target.closest<HTMLButtonElement>('[data-pm-cp-adopt]');
    if (adoptBtn) {
      const cand = cpCandidates[Number(adoptBtn.dataset.pmCpAdopt)];
      if (!cand) return;
      const t = q<HTMLInputElement>('[data-pm-f-title]');
      const b = q<HTMLTextAreaElement>('[data-pm-f-body]');
      const n = q<HTMLTextAreaElement>('[data-pm-f-neg]');
      if (t && cand.title && (!activeId || !t.value.trim())) t.value = cand.title;
      if (b && cand.body !== undefined) b.value = cand.body;
      if (n && cand.negative !== undefined) n.value = cand.negative;
      if (!activeId) adoptedFromAi = true;
      syncDirty();
      renderUsePanel(false);
      showToast('已采纳到编辑器（尚未保存，请确认后点击保存）', 'ok');
    }
  };

  const onInput = (ev: Event): void => {
    const target = ev.target as HTMLElement;
    if (target.matches('[data-pm-search]')) {
      searchQuery = (target as HTMLInputElement).value.trim();
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { searchTimer = null; void fetchList(true); }, 200);
      return;
    }
    if (target.matches('[data-pm-slot-in]')) {
      const name = target.getAttribute('data-pm-slot-in') || '';
      const val = (target as HTMLInputElement | HTMLSelectElement).value;
      slotValues[name] = val;
      if (val.trim()) target.removeAttribute('aria-invalid');
      updatePreviewBox();
      return;
    }
    if (target.matches('[data-pm-f-title],[data-pm-f-body],[data-pm-f-neg],[data-pm-f-tags],[data-pm-f-notes],[data-pm-f-size],[data-pm-f-profile]')) {
      syncDirty();
      if (target.matches('[data-pm-f-body],[data-pm-f-profile]')) renderUsePanel(false);
    }
  };

  const onKeyDown = (ev: KeyboardEvent): void => {
    if ((ev.metaKey || ev.ctrlKey) && (ev.key === 's' || ev.key === 'S') && root.contains(ev.target as Node)) {
      ev.preventDefault();
      void handleSave();
    }
  };
  const onHashChange = (): void => {
    if (/[?&]legacy_prompts=(1|true)\b/i.test(window.location.hash)) { controller.destroy(); return; }
    if (!host.hidden) void applyHashParams();
  };
  const onViewEnter = (ev: Event): void => {
    if (/[?&]legacy_prompts=(1|true)\b/i.test(window.location.hash)) { controller.destroy(); return; }
    if ((ev as CustomEvent<{ view?: string }>).detail?.view === 'prompts') void refresh(false);
  };
  const onPromptsChanged = (): void => { void fetchList(true); };

  root.addEventListener('click', onClick);
  root.addEventListener('input', onInput);
  root.addEventListener('change', onInput);
  root.addEventListener('keydown', onKeyDown);
  window.addEventListener('hashchange', onHashChange);
  window.addEventListener('ms:view-enter', onViewEnter);
  window.addEventListener('ms:prompts-changed', onPromptsChanged);

  const controller: PromptsViewController = {
    refresh,
    destroy() {
      listAbort?.abort();
      detailAbort?.abort();
      if (searchTimer) clearTimeout(searchTimer);
      hideMgHost();
      document.querySelector('.ms-pm2-io-overlay')?.remove();
      root.removeEventListener('click', onClick);
      root.removeEventListener('input', onInput);
      root.removeEventListener('change', onInput);
      root.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('ms:view-enter', onViewEnter);
      window.removeEventListener('ms:prompts-changed', onPromptsChanged);
      root.remove();
      for (const el of legacyHidden) el.classList.remove('ms-pm2-legacy-hidden');
      if (activeController === controller) activeController = null;
    },
  };

  activeController = controller;
  void refresh(true);
  return controller;
}

export default mountPromptsView;
