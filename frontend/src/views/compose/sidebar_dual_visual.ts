/**
 * `#compose` 右栏「双档案」+「视觉浮现」Tab：双档案并行对比、宽屏对照模态与封面工坊。
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import {
  waitForComposeJob,
  type ComposeApiClient,
  type ComposeSessionDetail,
  type DualGenerateResponse,
  type VisualPresetItem,
} from './api';
import { askComposePrompt, formatDualUsage } from './store';

export interface DualVisualDeps {
  api: ComposeApiClient;
  getDetail: () => ComposeSessionDetail | null;
  getSlug: () => string;
  isDisposed: () => boolean;
  onReload: (slug: string) => Promise<void>;
}

export interface DualVisualController {
  onDualActivated(): void;
  onVisualActivated(): void;
  onDetailUpdated(d: ComposeSessionDetail | null, visualActive: boolean): void;
  destroy(): void;
}

export function createDualVisualPanes(
  dualBody: HTMLElement,
  cvBody: HTMLElement,
  deps: DualVisualDeps,
): DualVisualController {
  let profilesLoaded = false;
  let aiProfiles: Record<string, unknown> = {};
  let defaultProfile = '';
  let dualA = '';
  let dualB = '';
  let dualRes: DualGenerateResponse | null = null;
  let dualNote = '选两个已配置档案并行出两版，支持打开 1040px 宽屏对照台逐段比对。';

  let cvTpl = 'vermilion-slab';
  let cvArt = '';
  let cvTitle = '';
  let cvHook = '';
  let cvFs = 'M';
  let cvAl = 'left';
  let cvSvg = '';
  let cvPresets: VisualPresetItem[] = [];
  let cvPresetsLoaded = false;
  let cvPresetFail = '';
  let cvTimer: ReturnType<typeof setTimeout> | null = null;
  let cvSeq = 0;

  const openDualWideModal = (): void => {
    if (!dualRes) return;
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.innerHTML =
      `<div class="modal ms-cm2-dual-modal" role="dialog" aria-modal="true" aria-label="双档案宽屏对照台">` +
      `<div class="ms-cm2-sec-head" style="margin-bottom:4px">` +
      `<strong style="font-size:15px">⚖️ 双档案宽屏对照台</strong>` +
      `<button type="button" class="btn btn-ghost btn-sm" data-dw-close>✕</button>` +
      `</div>` +
      `<div class="ms-cm2-dual-grid">` +
      `<div class="ms-cm2-dual-col">` +
      `<div class="ms-cm2-dual-h"><span>档案 A · ${escHtml(dualRes.usage_a?.profile || dualA || 'A')}</span><span class="tnum">${escHtml(formatDualUsage(dualRes.usage_a))}</span></div>` +
      `<pre class="ms-cm2-dual-body">${escHtml(dualRes.text_a || '')}</pre>` +
      `</div>` +
      `<div class="ms-cm2-dual-col">` +
      `<div class="ms-cm2-dual-h"><span>档案 B · ${escHtml(dualRes.usage_b?.profile || dualB || 'B')}</span><span class="tnum">${escHtml(formatDualUsage(dualRes.usage_b))}</span></div>` +
      `<pre class="ms-cm2-dual-body">${escHtml(dualRes.text_b || '')}</pre>` +
      `</div>` +
      `</div>` +
      `<div class="modal-actions">` +
      `<button type="button" class="btn" data-dw-pick="a">⬅ 选 A 进裁决</button>` +
      `<button type="button" class="btn" data-dw-keep>🔄 保留双版草稿</button>` +
      `<button type="button" class="btn btn-primary" data-dw-pick="b">选 B 进裁决 ➡</button>` +
      `</div></div>`;
    document.body.appendChild(ov);
    const close = (): void => { document.removeEventListener('keydown', onEsc); ov.remove(); };
    const onEsc = (e: KeyboardEvent): void => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', onEsc);
    ov.addEventListener('click', (e) => { if (e.target === ov) close(); });
    ov.querySelector('[data-dw-close]')?.addEventListener('click', close);
    ov.addEventListener('click', async (ev) => {
      const t = ev.target as HTMLElement | null;
      const slug = deps.getSlug();
      if (!t || !slug || !dualRes) return;
      const pickBtn = t.closest<HTMLButtonElement>('[data-dw-pick]');
      if (pickBtn) {
        const pick = pickBtn.getAttribute('data-dw-pick') || 'a';
        const text = pick === 'a' ? dualRes.text_a || '' : dualRes.text_b || '';
        pickBtn.disabled = true;
        try {
          await deps.api.dualAction({ action: 'pick', slug, text, pick });
          dualNote = `已选 ${pick.toUpperCase()} 版进入裁决流`;
          close();
          await deps.onReload(slug);
        } catch (err) {
          showToast(`采纳失败：${err instanceof Error ? err.message : String(err)}`, 'err');
          pickBtn.disabled = false;
        }
        return;
      }
      const keepBtn = t.closest<HTMLButtonElement>('[data-dw-keep]');
      if (keepBtn) {
        keepBtn.disabled = true;
        try {
          const res = await deps.api.dualAction({
            action: 'keep',
            slug,
            text_a: dualRes.text_a || '',
            text_b: dualRes.text_b || '',
            profile_a: dualA || defaultProfile,
            profile_b: dualB || defaultProfile,
          });
          const drafts = Array.isArray(res.drafts)
            ? res.drafts.map((p) => String(p).split('/').pop()).join('、')
            : '';
          dualNote = `双版已存为草稿：${drafts}`;
          close();
          renderDual();
        } catch (err) {
          showToast(`保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
          keepBtn.disabled = false;
        }
      }
    });
  };

  const renderDual = (): void => {
    const names = Object.keys(aiProfiles);
    const optHtml = (selected: string): string =>
      names.length
        ? names.map((n) => `<option value="${escHtml(n)}"${n === selected ? ' selected' : ''}>${escHtml(n)}</option>`).join('')
        : '<option value="">（无已配置档案）</option>';

    const previewHtml = dualRes
      ? `<div class="ms-cm2-dual-sum">` +
        `<div class="ms-cm2-dual-sumrow"><span class="ms-cm2-dual-h">A · ${escHtml(dualRes.usage_a?.profile || 'A')}</span><span class="tnum">${escHtml(formatDualUsage(dualRes.usage_a))}</span></div>` +
        `<p class="ms-cm2-hint">${escHtml((dualRes.text_a || '').slice(0, 90))}…</p>` +
        `<div class="ms-cm2-dual-sumrow"><span class="ms-cm2-dual-h">B · ${escHtml(dualRes.usage_b?.profile || 'B')}</span><span class="tnum">${escHtml(formatDualUsage(dualRes.usage_b))}</span></div>` +
        `<p class="ms-cm2-hint">${escHtml((dualRes.text_b || '').slice(0, 90))}…</p>` +
        `<div class="action-row" style="gap:6px;margin-top:6px">` +
        `<button type="button" class="btn btn-sm" data-dual-pick="a">⬅ 选 A</button>` +
        `<button type="button" class="btn btn-sm" data-dual-pick="b">选 B ➡</button>` +
        `<button type="button" class="btn btn-primary btn-sm" data-dual-wide>⤢ 宽屏对照</button>` +
        `</div></div>`
      : '';

    dualBody.innerHTML =
      `<div class="ms-cm2-sec-head"><span>⚖️ 双档案并行对比</span><span class="badge queued">宽屏对照</span></div>` +
      `<div class="ms-cm2-dual-pickers">` +
      `<label class="field">档案 A <select class="input" data-dual-a>${optHtml(dualA)}</select></label>` +
      `<label class="field">档案 B <select class="input" data-dual-b>${optHtml(dualB)}</select></label>` +
      `</div>` +
      `<div class="action-row" style="gap:6px"><button type="button" class="btn btn-primary btn-sm" data-dual-gen>⚖️ 并行生成</button>` +
      (dualRes ? `<button type="button" class="btn btn-sm" data-dual-wide>⤢ 打开宽屏对照台</button>` : '') +
      `</div>` +
      `<p class="ms-cm2-hint">${escHtml(dualNote)}</p>` +
      previewHtml;
  };

  const refreshCoverPreview = async (): Promise<void> => {
    const seq = ++cvSeq;
    try {
      const d = deps.getDetail();
      const res = await deps.api.renderVisualCover({
        template: cvTpl,
        params: { title: cvTitle || d?.title || '', hook: cvHook, font_size: cvFs, align: cvAl },
        article: cvArt || null,
      });
      if (seq !== cvSeq || deps.isDisposed()) return;
      cvSvg = res.svg || '';
      if (!cvTitle && res.params?.title) cvTitle = res.params.title;
      if (!cvHook && res.params?.hook) cvHook = res.params.hook;
      const prevEl = cvBody.querySelector<HTMLElement>('[data-cv-prev]');
      if (prevEl) prevEl.innerHTML = cvSvg;
    } catch (err) {
      if (!isAbortError(err)) showToast(`封面预览失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const renderVisual = (): void => {
    const builtIn: Array<[string, string]> = [
      ['vermilion-slab', '朱砂拓'],
      ['indigo-slab', '青黛拓'],
    ];
    const custom = cvPresets.filter((p) => p.kind === 'cover' && p.template);
    const chips =
      builtIn.map(([k, label]) => `<button type="button" class="chip${cvTpl === k ? ' is-active' : ''}" data-cv-tpl="${k}">${label}</button>`).join('') +
      custom.map((p) => `<button type="button" class="chip${cvTpl === p.template ? ' is-active' : ''}" data-cv-tpl="${escHtml(p.template || '')}">${escHtml(p.label || p.id)}</button>`).join('') +
      (cvPresetFail ? `<div class="ms-cm2-err">预设加载失败：${escHtml(cvPresetFail)}</div>` : '');

    cvBody.innerHTML =
      `<div class="ms-cm2-sec-head"><span>🎨 封面工坊</span></div>` +
      `<div class="chips">${chips}</div>` +
      `<input class="input" data-cv-title value="${escHtml(cvTitle)}" placeholder="主标题（缺省取会话/正稿）">` +
      `<input class="input" data-cv-hook value="${escHtml(cvHook)}" placeholder="副题 hook（选填）">` +
      `<div class="action-row" style="gap:6px">` +
      `<label class="field">字号 <select class="input" data-cv-fs>${['S', 'M', 'L'].map((s) => `<option${cvFs === s ? ' selected' : ''}>${s}</option>`).join('')}</select></label>` +
      `<label class="field">对齐 <select class="input" data-cv-al>` +
      `<option value="left"${cvAl === 'left' ? ' selected' : ''}>左</option>` +
      `<option value="center"${cvAl === 'center' ? ' selected' : ''}>中</option>` +
      `<option value="right"${cvAl === 'right' ? ' selected' : ''}>右</option>` +
      `</select></label>` +
      `</div>` +
      `<div class="ms-cm2-cv-prev" data-cv-prev>${cvSvg || '<p class="ms-cm2-hint" style="padding:12px">切换至「视觉浮现」自动预览封面…</p>'}</div>` +
      `<div class="action-row" style="gap:6px">` +
      `<button type="button" class="btn btn-primary btn-sm" data-cv-export style="flex:1">导出 PNG</button>` +
      `<button type="button" class="btn btn-sm" data-cv-save-preset>存为模板</button>` +
      `</div>`;
  };

  dualBody.addEventListener('change', (ev) => {
    const sel = ev.target as HTMLSelectElement | null;
    if (!sel) return;
    if (sel.hasAttribute('data-dual-a')) dualA = sel.value;
    if (sel.hasAttribute('data-dual-b')) dualB = sel.value;
  });
  dualBody.addEventListener('click', async (ev) => {
    const t = ev.target as HTMLElement | null;
    const slug = deps.getSlug();
    if (!t || !slug) return;
    if (t.closest('[data-dual-wide]')) { openDualWideModal(); return; }
    const gen = t.closest<HTMLButtonElement>('[data-dual-gen]');
    if (gen) {
      if (!dualA || !dualB) { dualNote = '需要两个已配置档案'; renderDual(); return; }
      if (dualA === dualB) { dualNote = '两个档案相同——对比无意义，请选不同档案'; renderDual(); return; }
      gen.disabled = true;
      dualNote = '并行生成中…';
      renderDual();
      try {
        dualRes = (await deps.api.dualAction({ action: 'generate', slug, profile_a: dualA, profile_b: dualB })) as DualGenerateResponse;
        dualNote = '两版已就绪——点击「⤢ 宽屏对照」并排精读后选优。';
      } catch (err) {
        dualNote = `对比失败：${err instanceof Error ? err.message : String(err)}`;
      }
      renderDual();
      return;
    }
    const pickBtn = t.closest<HTMLButtonElement>('[data-dual-pick]');
    if (pickBtn && dualRes) {
      const pick = pickBtn.getAttribute('data-dual-pick') || 'a';
      const text = pick === 'a' ? dualRes.text_a || '' : dualRes.text_b || '';
      pickBtn.disabled = true;
      try {
        await deps.api.dualAction({ action: 'pick', slug, text, pick });
        dualNote = `已选 ${pick.toUpperCase()} 版进入裁决流`;
        await deps.onReload(slug);
      } catch (err) {
        dualNote = `采纳失败：${err instanceof Error ? err.message : String(err)}`;
        renderDual();
      }
    }
  });

  const scheduleCoverPreview = (): void => {
    if (cvTimer) clearTimeout(cvTimer);
    cvTimer = setTimeout(() => { void refreshCoverPreview(); }, 300);
  };
  cvBody.addEventListener('click', async (ev) => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    const tplBtn = t.closest<HTMLElement>('[data-cv-tpl]');
    if (tplBtn) { cvTpl = tplBtn.getAttribute('data-cv-tpl') || 'vermilion-slab'; renderVisual(); scheduleCoverPreview(); return; }
    const expBtn = t.closest<HTMLButtonElement>('[data-cv-export]');
    if (expBtn) {
      expBtn.disabled = true;
      try {
        const started = await deps.api.saveAndExportCover({
          article: cvArt,
          template: cvTpl,
          params: { title: cvTitle, hook: cvHook, font_size: cvFs, align: cvAl },
        });
        const job = await waitForComposeJob(deps.api, started.job_id);
        const r = job.result ?? {};
        if (job.status === 'failed' || r.ok === false) {
          showToast(`导出失败：${String(r.error || job.error || '未知错误')}`, 'err');
        } else {
          showToast(`导出完成：${String(r.png || 'cover.png').split('/').pop()}`, 'ok');
        }
      } catch (err) {
        showToast(`导出失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        expBtn.disabled = false;
      }
      return;
    }
    if (t.closest('[data-cv-save-preset]')) {
      const id = await askComposePrompt({
        title: '存为封面模板',
        placeholder: '输入 kebab 模板 id（如 my-cover）',
        confirmText: '保存模板',
        validate: (v) => (!v ? '模板 id 不能为空' : !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(v) ? '须为小写字母/数字/连字符' : null),
      });
      if (!id) return;
      try {
        await deps.api.saveVisualPreset({ id, label: id, template: cvTpl, params: { title: cvTitle, hook: cvHook, font_size: cvFs, align: cvAl } });
        showToast(`模板已保存：${id}`, 'ok');
        cvPresets = await deps.api.listVisualPresets();
        renderVisual();
      } catch (err) {
        showToast(`模板保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
    }
  });
  cvBody.addEventListener('input', (ev) => {
    const el = ev.target as HTMLInputElement | null;
    if (!el) return;
    if (el.hasAttribute('data-cv-title')) { cvTitle = el.value; scheduleCoverPreview(); }
    else if (el.hasAttribute('data-cv-hook')) { cvHook = el.value; scheduleCoverPreview(); }
  });
  cvBody.addEventListener('change', (ev) => {
    const el = ev.target as HTMLSelectElement | null;
    if (!el) return;
    if (el.hasAttribute('data-cv-fs')) { cvFs = el.value; scheduleCoverPreview(); }
    else if (el.hasAttribute('data-cv-al')) { cvAl = el.value; scheduleCoverPreview(); }
  });

  renderDual();
  renderVisual();

  return {
    onDualActivated(): void {
      if (profilesLoaded) return;
      profilesLoaded = true;
      void deps.api
        .listAiProfiles()
        .then(({ profiles, defaultProfile: def }) => {
          aiProfiles = profiles;
          defaultProfile = def;
          const names = Object.keys(profiles);
          dualA = names[0] || def;
          dualB = names[1] || names[0] || def;
          renderDual();
        })
        .catch(() => { renderDual(); });
    },
    onVisualActivated(): void {
      if (!cvPresetsLoaded) {
        cvPresetsLoaded = true;
        void deps.api
          .listVisualPresets()
          .then((list) => { cvPresets = list; cvPresetFail = ''; renderVisual(); })
          .catch((err) => { cvPresetFail = err instanceof Error ? err.message : '服务未响应'; renderVisual(); });
      }
      if (!cvSvg) void refreshCoverPreview();
    },
    onDetailUpdated(d: ComposeSessionDetail | null, visualActive: boolean): void {
      if (d?.final_article && d.final_article !== cvArt) {
        cvArt = d.final_article;
        cvSvg = '';
        if (visualActive) void refreshCoverPreview();
      }
    },
    destroy(): void {
      if (cvTimer) clearTimeout(cvTimer);
      cvTimer = null;
    },
  };
}
