/**
 * `#sources` 源中枢弹窗与抽屉模块：
 * - 源详情抽屉（查看边界 / 编辑配置 / 验证 / 启停 / 打开源级 AI 配置）
 * - 添加源对话框（左选类型 → 右填配置 + 失焦校验 → 测试连接 `/api/sources/probe` → 接上）
 * - 源级 AI 配置弹窗（profile / model / temperature 0-2 / prompt_override）
 */

import { escHtml, showToast } from '../../core/dom';
import type { SourceItem, SourcesApiClient } from './api';
import {
  SRC_ADD_TYPES,
  SRC_FIELDS,
  SRC_TYPES,
  srcStatusText,
  validateSourceField,
  type SourceAddType,
} from './store';

export interface SourceModalsDeps {
  api: SourcesApiClient;
  getSources: () => readonly SourceItem[];
  onChanged: () => Promise<void>;
  onToggleEnabled: (id: string, nextEnabled: boolean) => Promise<void>;
  onVerify: (id: string) => Promise<void>;
}

export interface SourceModalsHandle {
  openDrawer(id: string): void;
  closeDrawer(): void;
  openAddModal(type?: SourceAddType): void;
  openAiModal(id: string): Promise<void>;
  closeAll(): void;
  isAnyOpen(): boolean;
  destroy(): void;
}

export function createSourceModals(host: HTMLElement, deps: SourceModalsDeps): SourceModalsHandle {
  let disposed = false;
  let drawerId = '';
  let addType: SourceAddType = 'rss';
  let aiSourceId = '';

  const wrap = document.createElement('div');
  wrap.className = 'ms-src2-overlays';
  wrap.innerHTML =
    `<aside class="ms-src2-drawer" data-s2-drawer hidden aria-label="源详情">` +
    `<div class="ms-src2-drawer-h"><b data-s2-drawer-t>源详情</b><button type="button" class="btn btn-ghost" data-s2-mact="close-drawer" aria-label="关闭">✕</button></div>` +
    `<div class="ms-src2-drawer-b" data-s2-drawer-b></div>` +
    `</aside>` +
    `<div class="ms-src2-modal-ov" data-s2-add-ov hidden>` +
    `<div class="ms-src2-modal" role="dialog" aria-modal="true" aria-label="添加源">` +
    `<header class="ms-src2-modal-h"><h3>添加源</h3><button type="button" class="btn btn-ghost" data-s2-mact="close-add">✕</button></header>` +
    `<div class="ms-src2-modal-b">` +
    `<p class="ms-src2-hint">先选一种源，再告诉它去哪里取内容。名字可以不改，会自动起。</p>` +
    `<div class="ms-src2-add-grid">` +
    `<div class="ms-src2-add-types" role="radiogroup" data-s2-add-types></div>` +
    `<div class="ms-src2-add-fields" data-s2-add-fields></div>` +
    `</div>` +
    `<div data-s2-probe-res aria-live="polite"></div>` +
    `</div>` +
    `<footer class="ms-src2-modal-f">` +
    `<button type="button" class="btn" data-s2-mact="probe">测试连接</button>` +
    `<div class="ms-src2-acts">` +
    `<button type="button" class="btn" data-s2-mact="close-add">取消</button>` +
    `<button type="button" class="btn btn-primary" data-s2-mact="submit-add">接上</button>` +
    `</div>` +
    `</footer>` +
    `</div>` +
    `</div>` +
    `<div class="ms-src2-modal-ov" data-s2-ai-ov hidden>` +
    `<div class="ms-src2-modal ms-src2-modal-sm" role="dialog" aria-modal="true" aria-label="源级 AI 配置">` +
    `<header class="ms-src2-modal-h"><h3 data-s2-ai-title>源级 AI 配置</h3><button type="button" class="btn btn-ghost" data-s2-mact="close-ai">✕</button></header>` +
    `<div class="ms-src2-modal-b">` +
    `<label class="ms-src2-field"><span>AI Profile</span><select class="input" data-s2-ai-profile></select></label>` +
    `<label class="ms-src2-field"><span>模型（可选覆盖）</span><input class="input" data-s2-ai-model placeholder="model"></label>` +
    `<label class="ms-src2-field"><span>温度（0–2，可选）</span><input class="input" type="number" step="0.1" min="0" max="2" data-s2-ai-temp placeholder="0.0 - 2.0"></label>` +
    `<label class="ms-src2-field"><span>提示词覆盖（prompt_override）</span><textarea class="input" rows="4" data-s2-ai-prompt placeholder="留空使用全局默认"></textarea></label>` +
    `</div>` +
    `<footer class="ms-src2-modal-f">` +
    `<span></span>` +
    `<div class="ms-src2-acts">` +
    `<button type="button" class="btn" data-s2-mact="close-ai">取消</button>` +
    `<button type="button" class="btn btn-primary" data-s2-mact="save-ai">保存</button>` +
    `</div>` +
    `</footer>` +
    `</div>` +
    `</div>`;

  host.appendChild(wrap);

  const drawerEl = wrap.querySelector<HTMLElement>('[data-s2-drawer]')!;
  const drawerTitle = wrap.querySelector<HTMLElement>('[data-s2-drawer-t]')!;
  const drawerBody = wrap.querySelector<HTMLElement>('[data-s2-drawer-b]')!;
  const addOv = wrap.querySelector<HTMLElement>('[data-s2-add-ov]')!;
  const addTypesEl = wrap.querySelector<HTMLElement>('[data-s2-add-types]')!;
  const addFieldsEl = wrap.querySelector<HTMLElement>('[data-s2-add-fields]')!;
  const probeResEl = wrap.querySelector<HTMLElement>('[data-s2-probe-res]')!;
  const aiOv = wrap.querySelector<HTMLElement>('[data-s2-ai-ov]')!;
  const aiTitleEl = wrap.querySelector<HTMLElement>('[data-s2-ai-title]')!;
  const aiProfileEl = wrap.querySelector<HTMLSelectElement>('[data-s2-ai-profile]')!;
  const aiModelEl = wrap.querySelector<HTMLInputElement>('[data-s2-ai-model]')!;
  const aiTempEl = wrap.querySelector<HTMLInputElement>('[data-s2-ai-temp]')!;
  const aiPromptEl = wrap.querySelector<HTMLTextAreaElement>('[data-s2-ai-prompt]')!;

  const findSource = (id: string): SourceItem | undefined => deps.getSources().find((s) => s.id === id);

  const renderDrawer = (s: SourceItem): void => {
    const cfg = s.config ?? {};
    const meta = SRC_TYPES[s.type];
    const field = (k: string, label: string, val: string | number | undefined, help: string) =>
      `<label class="ms-src2-field"><span>${label}</span><input class="input" data-s2-df="${k}" value="${escHtml(val == null ? '' : String(val))}"><small>${help}</small></label>`;

    let readFields = '<p class="ms-src2-hint">这个源不需要额外配置。</p>';
    if (s.type === 'radar_hub') {
      readFields =
        field('base', '雷达服务地址', cfg.base, '只认本机地址（127.0.0.1）。') +
        `<label class="ms-src2-field"><span>订阅筛选</span><textarea class="input" rows="3" data-s2-df="subs">${escHtml((s.subscriptions ?? []).join('\n'))}</textarea><small>每行一条；留空就全部拉取。</small></label>`;
    } else if (s.type === 'kb') {
      readFields = field('root', '知识库文件夹', cfg.root, '目录里的文档会登记成素材；正文不复制，只记引用。');
    } else if (s.type === 'dir') {
      readFields = field('path', '本地文件夹', cfg.path, '扫描其中的 .md 文档；只记路径，不复制正文。');
    } else if (s.type === 'rss') {
      readFields = field('url', '订阅地址', cfg.url, 'RSS 或 Atom 地址。');
    } else if (s.type === 'favvault_nexus') {
      readFields =
        field('base', '服务地址', cfg.base, '仅限本机回环或 Tailscale 地址；令牌请用环境变量或 ~/.config/favvault/musespiral.token。') +
        field('limit', '每次拉取上限', cfg.limit == null ? '20' : String(cfg.limit), '1–100 的整数（默认 20）。');
    } else if (s.type === 'booksource') {
      readFields = '<p class="ms-src2-hint">订阅在「<a href="#books?tab=subs">书籍 → 订阅与书源</a>」里管理。</p>';
    }

    drawerTitle.textContent = s.label || s.id;
    drawerBody.innerHTML =
      `<dl class="ms-src2-kv">` +
      `<div><dt>类型</dt><dd>${escHtml(meta?.name || s.type)}</dd></div>` +
      `<div><dt>状态</dt><dd>${escHtml(srcStatusText(s))}</dd></div>` +
      `<div><dt>边界</dt><dd>${meta?.net ? '会访问外网（仅手动刷新/搜索时）' : '只读本机内容，不出网'}</dd></div>` +
      `</dl>` +
      `<div class="ms-src2-sec-t">读什么</div>${readFields}` +
      `<div class="ms-src2-sec-t">得什么</div>` +
      `<p class="ms-src2-hint">${escHtml(meta?.gets || '')}${meta?.mtype ? `（素材类型 ${escHtml(meta.mtype)}）` : ''}</p>` +
      (s.type === 'booksource' || s.type === 'web'
        ? ''
        : `<div class="ms-src2-sec-t">AI 加工</div><button type="button" class="btn" data-s2-mact="open-ai" data-sid="${escHtml(s.id)}">源级 AI 配置（只影响该源素材）</button>`) +
      `<div class="ms-src2-acts" style="margin-top:16px">` +
      `<button type="button" class="btn" data-s2-mact="verify-drawer" data-sid="${escHtml(s.id)}">验证</button>` +
      `<button type="button" class="btn" data-s2-mact="toggle-drawer" data-sid="${escHtml(s.id)}">${s.enabled === false ? '启用' : '停用'}</button>` +
      `<button type="button" class="btn btn-primary" data-s2-mact="save-drawer" data-sid="${escHtml(s.id)}">保存配置</button>` +
      `</div>`;
  };

  const renderAddModal = (): void => {
    const existing = deps.getSources();
    addTypesEl.innerHTML = SRC_ADD_TYPES.map((t) => {
      const meta = SRC_TYPES[t];
      const has = existing.some((s) => s.type === t);
      return (
        `<button type="button" class="ms-src2-type-btn${addType === t ? ' is-active' : ''}" role="radio" aria-checked="${addType === t}" data-s2-pick="${t}">` +
        `<span class="t">${escHtml(meta.name)}${has ? ' · 已接' : ''}</span>` +
        `<span class="d">得「${escHtml(meta.gets)}」</span>` +
        `</button>`
      );
    }).join('');

    const fields = SRC_FIELDS[addType];
    addFieldsEl.innerHTML =
      `<label class="ms-src2-field"><span>起个名字（可不填）</span>` +
      `<input class="input" data-s2-af="label" placeholder="${escHtml(SRC_TYPES[addType].name)}" autocomplete="off">` +
      `<small>留空就叫「${escHtml(SRC_TYPES[addType].name)}」，源 id 会自动生成。</small></label>` +
      fields
        .map(
          (f) =>
            `<label class="ms-src2-field"><span>${escHtml(f.label)}${f.req ? ' *' : ''}</span>` +
            (f.ta
              ? `<textarea class="input" rows="3" data-s2-af="${f.k}"></textarea>`
              : `<input class="input" data-s2-af="${f.k}" value="${escHtml(f.value || '')}" placeholder="${escHtml(f.ph || '')}" autocomplete="off">`) +
            `<small>${escHtml(f.help)}</small>` +
            `<span class="ms-src2-ferr" data-s2-aerr="${f.k}"></span>` +
            `</label>`,
        )
        .join('');
    probeResEl.innerHTML = '';
  };

  const readAddValues = (): { label: string; config: Record<string, string | number>; subs: string[]; ok: boolean } => {
    const getVal = (k: string): string =>
      (addFieldsEl.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[data-s2-af="${k}"]`)?.value || '').trim();
    let ok = true;
    for (const f of SRC_FIELDS[addType]) {
      const msg = validateSourceField(addType, f.k, getVal(f.k));
      const errEl = addFieldsEl.querySelector<HTMLElement>(`[data-s2-aerr="${f.k}"]`);
      if (errEl) errEl.textContent = msg;
      if (msg) ok = false;
    }
    const config: Record<string, string | number> = {};
    if (addType === 'rss') config.url = getVal('url');
    else if (addType === 'radar_hub') config.base = getVal('base');
    else if (addType === 'kb') config.root = getVal('root');
    else if (addType === 'dir') config.path = getVal('path');
    else if (addType === 'favvault_nexus') {
      const base = getVal('base');
      if (base) config.base = base;
      const lim = getVal('limit');
      if (lim) config.limit = Number(lim);
    }
    const subs =
      addType === 'radar_hub'
        ? getVal('subs')
            .split('\n')
            .map((x) => x.trim())
            .filter(Boolean)
        : [];
    const label = getVal('label') || SRC_TYPES[addType].name;
    return { label, config, subs, ok };
  };

  const openDrawer = (id: string): void => {
    const s = findSource(id);
    if (!s) return;
    drawerId = id;
    renderDrawer(s);
    drawerEl.hidden = false;
  };

  const closeDrawer = (): void => {
    drawerId = '';
    drawerEl.hidden = true;
  };

  const openAddModal = (type?: SourceAddType): void => {
    addType = type && SRC_FIELDS[type] ? type : 'rss';
    renderAddModal();
    addOv.hidden = false;
  };

  const openAiModal = async (id: string): Promise<void> => {
    const s = findSource(id);
    if (!s) return;
    aiSourceId = id;
    const cfg = s.ai_config ?? {};
    aiTitleEl.textContent = `源级 AI 配置 · ${s.label || s.id}`;
    aiModelEl.value = cfg.model || '';
    aiTempEl.value = cfg.temperature == null ? '' : String(cfg.temperature);
    aiPromptEl.value = cfg.prompt_override || '';
    aiProfileEl.innerHTML = '<option value="">（全局路由）</option>';
    aiOv.hidden = false;
    const profiles = await deps.api.getAiProfiles();
    if (disposed || aiSourceId !== id) return;
    aiProfileEl.innerHTML =
      '<option value="">（全局路由）</option>' +
      profiles.map((p) => `<option value="${escHtml(p)}"${p === cfg.profile ? ' selected' : ''}>${escHtml(p)}</option>`).join('');
  };

  const closeAll = (): void => {
    closeDrawer();
    addOv.hidden = true;
    aiOv.hidden = true;
  };

  const onClick = (ev: MouseEvent): void => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    if (t === addOv) {
      addOv.hidden = true;
      return;
    }
    if (t === aiOv) {
      aiOv.hidden = true;
      return;
    }

    const pick = t.closest<HTMLElement>('[data-s2-pick]');
    if (pick) {
      addType = pick.getAttribute('data-s2-pick') as SourceAddType;
      renderAddModal();
      return;
    }

    const actBtn = t.closest<HTMLElement>('[data-s2-mact]');
    if (!actBtn) return;
    const act = actBtn.getAttribute('data-s2-mact');
    const sid = actBtn.getAttribute('data-sid') || '';

    if (act === 'close-drawer') {
      closeDrawer();
    } else if (act === 'close-add') {
      addOv.hidden = true;
    } else if (act === 'close-ai') {
      aiOv.hidden = true;
    } else if (act === 'open-ai' && sid) {
      void openAiModal(sid);
    } else if (act === 'verify-drawer' && sid) {
      void deps.onVerify(sid).then(() => {
        const refreshed = findSource(sid);
        if (refreshed && drawerId === sid) renderDrawer(refreshed);
      });
    } else if (act === 'toggle-drawer' && sid) {
      const s = findSource(sid);
      if (!s) return;
      void deps.onToggleEnabled(sid, s.enabled === false).then(() => {
        const refreshed = findSource(sid);
        if (refreshed && drawerId === sid) renderDrawer(refreshed);
      });
    } else if (act === 'save-drawer' && sid) {
      const s = findSource(sid);
      if (!s) return;
      const cfg: Record<string, string | number | undefined> = { ...(s.config ?? {}) };
      const readD = (k: string): string | null => {
        const el = drawerBody.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[data-s2-df="${k}"]`);
        return el ? el.value.trim() : null;
      };
      for (const k of ['base', 'root', 'path', 'url']) {
        const v = readD(k);
        if (v !== null) cfg[k] = v;
      }
      const limitRaw = readD('limit');
      if (limitRaw !== null && limitRaw !== '') cfg.limit = Number(limitRaw);
      const subsRaw = readD('subs');
      const subs =
        subsRaw !== null
          ? subsRaw
              .split('\n')
              .map((x) => x.trim())
              .filter(Boolean)
          : (s.subscriptions ?? []);
      void deps.api
        .saveSource({
          id: s.id,
          type: s.type,
          label: s.label,
          config: cfg,
          enabled: s.enabled !== false,
          subscriptions: subs,
          ai_config: s.ai_config ?? {},
        })
        .then(async () => {
          showToast(`已保存「${s.label || s.id}」的配置`, 'ok');
          await deps.onChanged();
          const refreshed = findSource(sid);
          if (refreshed && drawerId === sid) renderDrawer(refreshed);
        })
        .catch((err) => showToast(`保存失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
    } else if (act === 'probe') {
      const vals = readAddValues();
      if (!vals.ok) {
        probeResEl.innerHTML = '';
        return;
      }
      probeResEl.innerHTML = '<p class="ms-src2-hint">正在探测连接…</p>';
      void deps.api
        .probeSource(addType, vals.config)
        .then((res) => {
          const ok = res.state === 'ok';
          probeResEl.innerHTML = `<p class="ms-src2-probe ${ok ? 'is-ok' : 'is-bad'}">${ok ? '✓' : '⚠'} ${escHtml(res.detail || (ok ? '连接正常' : '探测失败'))}</p>`;
        })
        .catch((err) => {
          probeResEl.innerHTML = `<p class="ms-src2-probe is-bad">⚠ 探测失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
        });
    } else if (act === 'submit-add') {
      const vals = readAddValues();
      if (!vals.ok) {
        showToast('请先补全标有 * 的必填项', 'err');
        return;
      }
      void deps.api
        .saveSource({
          type: addType,
          label: vals.label,
          config: vals.config,
          subscriptions: vals.subs,
          enabled: true,
        })
        .then(async (res) => {
          addOv.hidden = true;
          const newId = res.source?.id || res.id || '';
          showToast(`已接上「${vals.label}」${newId ? `（id ${newId}）` : ''}，点「刷新」开始采集。`, 'ok');
          await deps.onChanged();
        })
        .catch((err) => showToast(`接入失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
    } else if (act === 'save-ai' && aiSourceId) {
      const s = findSource(aiSourceId);
      if (!s) return;
      const aiCfg: Record<string, unknown> = {};
      if (aiProfileEl.value) aiCfg.profile = aiProfileEl.value;
      if (aiModelEl.value.trim()) aiCfg.model = aiModelEl.value.trim();
      const rawT = aiTempEl.value.trim();
      if (rawT !== '') {
        const tv = Number(rawT);
        if (!Number.isFinite(tv) || tv < 0 || tv > 2) {
          showToast('温度必须在 0 到 2 之间', 'err');
          return;
        }
        aiCfg.temperature = tv;
      }
      if (aiPromptEl.value.trim()) aiCfg.prompt_override = aiPromptEl.value;
      void deps.api
        .saveSource({
          id: s.id,
          type: s.type,
          label: s.label,
          config: s.config ?? {},
          enabled: s.enabled !== false,
          subscriptions: s.subscriptions ?? [],
          ai_config: aiCfg,
        })
        .then(async () => {
          aiOv.hidden = true;
          showToast(`「${s.label || s.id}」AI 配置已保存`, 'ok');
          await deps.onChanged();
        })
        .catch((err) => showToast(`保存失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
    }
  };

  wrap.addEventListener('click', onClick);

  return {
    openDrawer,
    closeDrawer,
    openAddModal,
    openAiModal,
    closeAll,
    isAnyOpen: () => !drawerEl.hidden || !addOv.hidden || !aiOv.hidden,
    destroy() {
      disposed = true;
      wrap.removeEventListener('click', onClick);
      wrap.remove();
    },
  };
}
