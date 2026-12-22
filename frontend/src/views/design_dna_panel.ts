/**
 * 轨道 C1：跨作品风格基因库与一致性资产锁面板（`#design?tab=dna`）。
 *
 * 100% 独立懒加载 Vite chunk（零首屏包体开销）。
 * 对接：
 *  - GET  /api/style-dna
 *  - POST /api/style-dna/save   (confirm:true)
 *  - POST /api/style-dna/delete (confirm:true)
 *  - POST /api/style-dna/bind   (confirm:true)
 */
import { getJSON, postJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';

export interface StyleDnaItem {
  id: string;
  name: string;
  scope: 'global' | 'article' | 'book';
  brand_kit_id: string;
  voice_persona: string;
  visual_lock: {
    style_prompt_prefix: string;
    negative_prompt: string;
    aspect_ratio_default: string;
    seed: number | null;
    reference_asset_ids: string[];
  };
  video_defaults: {
    renderer: 'html_motion' | 'playwright' | 'pillow';
    transition: 'none' | 'fade' | 'crossfade';
    bgm_asset_id: string;
    bgm_volume_db: number;
  };
  builtin?: boolean;
  updated_at?: string;
}

export interface StyleDnaListResponse {
  ok: boolean;
  default_id: string;
  items: StyleDnaItem[];
  total: number;
}

export interface StyleDnaPanelOptions {
  getArticle?: () => string;
}

export interface StyleDnaPanelHandle {
  refresh: () => Promise<void>;
  destroy: () => void;
}

export function mountStyleDnaPanel(
  host: HTMLElement,
  opts: StyleDnaPanelOptions = {},
): StyleDnaPanelHandle {
  let items: StyleDnaItem[] = [];
  let defaultId = '';
  let disposed = false;

  host.innerHTML = `
    <div class="dna-panel" style="display:grid;grid-template-columns:minmax(280px,1.2fr) minmax(300px,1fr);gap:16px;padding:12px 0">
      <div>
        <div class="action-row" style="margin-bottom:10px">
          <strong style="font-size:15px">已沉淀风格基因库</strong>
          <button type="button" class="btn btn-ghost" id="dna-refresh" style="margin-left:auto">刷新</button>
        </div>
        <div id="dna-list" style="display:flex;flex-direction:column;gap:10px"></div>
      </div>
      <form id="dna-form" style="border:1px solid var(--line);border-radius:10px;padding:14px;background:var(--surface-2,transparent);display:flex;flex-direction:column;gap:8px">
        <strong style="font-size:14px">新建 / 更新风格基因</strong>
        <label class="field"><span>基因 ID（小写字母/数字/下划线）</span><input class="input" id="dna-id" placeholder="dna_warm_tech_v1" required></label>
        <label class="field"><span>名称</span><input class="input" id="dna-name" placeholder="暖纸极客专栏风" required></label>
        <div class="action-row">
          <label class="field" style="flex:1"><span>关联 Brand Kit ID</span><input class="input" id="dna-bk" placeholder="default_warm_paper"></label>
          <label class="field" style="flex:1"><span>关联文风人设</span><input class="input" id="dna-voice" placeholder="tech_columnist"></label>
        </div>
        <label class="field"><span>视觉风格前缀词 (style_prompt_prefix)</span><textarea class="input" id="dna-prefix" rows="2" placeholder="editorial warm paper illustration, clean ink linework"></textarea></label>
        <label class="field"><span>视觉负向词 (negative_prompt)</span><input class="input" id="dna-neg" placeholder="neon, cluttered text, watermark"></input></label>
        <div class="action-row">
          <label class="field" style="flex:1"><span>固定 Seed（可选）</span><input class="input" id="dna-seed" type="number" min="0" placeholder="421908"></label>
          <label class="field" style="flex:1"><span>默认视频渲染器</span>
            <select class="input" id="dna-renderer">
              <option value="html_motion">HTML 动效渲染</option>
              <option value="playwright">Playwright 静态渲染</option>
              <option value="pillow">Pillow 轻量渲染</option>
            </select>
          </label>
          <label class="field" style="flex:1"><span>默认转场</span>
            <select class="input" id="dna-transition">
              <option value="fade">淡入淡出 (fade)</option>
              <option value="crossfade">叠化 (crossfade)</option>
              <option value="none">无转场</option>
            </select>
          </label>
        </div>
        <div class="action-row" style="margin-top:6px">
          <button type="submit" class="btn btn-primary" id="dna-save-btn">保存风格基因</button>
          <button type="button" class="btn btn-ghost" id="dna-reset-btn">清空表单</button>
        </div>
      </form>
    </div>
  `;

  const listEl = host.querySelector<HTMLElement>('#dna-list');
  const formEl = host.querySelector<HTMLFormElement>('#dna-form');
  const val = (id: string) => (host.querySelector<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>(id)?.value ?? '').trim();
  const setVal = (id: string, v: string) => {
    const el = host.querySelector<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>(id);
    if (el) el.value = v;
  };

  const renderList = (): void => {
    if (!listEl) return;
    const currentArt = opts.getArticle?.() || '';
    if (!items.length) {
      listEl.innerHTML = '<p class="action-hint">暂无风格基因，请在右侧创建。</p>';
      return;
    }
    listEl.innerHTML = items.map((it) => {
      const isDef = it.id === defaultId;
      const seedTxt = it.visual_lock?.seed != null ? `seed:${it.visual_lock.seed}` : '随机 seed';
      return `
        <div class="dna-card" data-dna-id="${escHtml(it.id)}" style="border:1px solid var(--line);border-radius:10px;padding:12px">
          <div class="action-row" style="gap:6px;margin-bottom:6px">
            <strong>${escHtml(it.name)}</strong>
            <span class="badge">${escHtml(it.id)}</span>
            ${isDef ? '<span class="badge ok">默认</span>' : ''}
            ${it.builtin ? '<span class="badge">内置</span>' : ''}
          </div>
          <div class="muted" style="font-size:12px;line-height:1.5;margin-bottom:8px">
            <div>Brand Kit: ${escHtml(it.brand_kit_id || '未指定')} · 文风: ${escHtml(it.voice_persona || '默认')} · ${escHtml(seedTxt)}</div>
            <div>视觉前缀: ${escHtml(it.visual_lock?.style_prompt_prefix || '—')}</div>
            <div>视频默认: ${escHtml(it.video_defaults?.renderer || 'html_motion')} / 转场 ${escHtml(it.video_defaults?.transition || 'fade')}</div>
          </div>
          <div class="action-row" style="gap:6px">
            <button type="button" class="btn btn-primary" data-dna-bind-art="${escHtml(it.id)}"${currentArt ? '' : ' title="请先在顶部选择文章"'}>绑定到当前文章</button>
            <button type="button" class="btn btn-ghost" data-dna-edit="${escHtml(it.id)}">编辑</button>
            ${it.builtin ? '' : `<button type="button" class="btn btn-ghost" data-dna-del="${escHtml(it.id)}">删除</button>`}
          </div>
        </div>
      `;
    }).join('');
  };

  const refresh = async (): Promise<void> => {
    try {
      const res = await getJSON<StyleDnaListResponse>('/api/style-dna');
      if (disposed) return;
      items = Array.isArray(res.items) ? res.items : [];
      defaultId = res.default_id || '';
      renderList();
    } catch (err) {
      if (!disposed && listEl) {
        listEl.innerHTML = `<p class="action-hint">加载风格基因库失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
      }
    }
  };

  host.querySelector('#dna-refresh')?.addEventListener('click', () => { void refresh(); });
  host.querySelector('#dna-reset-btn')?.addEventListener('click', () => { formEl?.reset(); });

  listEl?.addEventListener('click', async (ev) => {
    const target = ev.target as Element | null;
    const bindBtn = target?.closest<HTMLElement>('[data-dna-bind-art]');
    if (bindBtn) {
      const dnaId = bindBtn.getAttribute('data-dna-bind-art') || '';
      const article = opts.getArticle?.() || '';
      if (!article) { showToast('请先在顶部选择目标文章', 'err'); return; }
      try {
        await postJSON('/api/style-dna/bind', { confirm: true, style_dna_id: dnaId, article });
        showToast(`已将风格基因「${dnaId}」绑定到 ${article}`, 'ok');
      } catch (err) {
        showToast(`绑定失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
      return;
    }
    const editBtn = target?.closest<HTMLElement>('[data-dna-edit]');
    if (editBtn) {
      const found = items.find((x) => x.id === editBtn.getAttribute('data-dna-edit'));
      if (!found) return;
      setVal('#dna-id', found.id);
      setVal('#dna-name', found.name);
      setVal('#dna-bk', found.brand_kit_id || '');
      setVal('#dna-voice', found.voice_persona || '');
      setVal('#dna-prefix', found.visual_lock?.style_prompt_prefix || '');
      setVal('#dna-neg', found.visual_lock?.negative_prompt || '');
      setVal('#dna-seed', found.visual_lock?.seed != null ? String(found.visual_lock.seed) : '');
      setVal('#dna-renderer', found.video_defaults?.renderer || 'html_motion');
      setVal('#dna-transition', found.video_defaults?.transition || 'fade');
      return;
    }
    const delBtn = target?.closest<HTMLElement>('[data-dna-del]');
    if (delBtn) {
      const dnaId = delBtn.getAttribute('data-dna-del') || '';
      try {
        await postJSON('/api/style-dna/delete', { confirm: true, id: dnaId });
        showToast(`已删除风格基因 ${dnaId}`, 'ok');
        await refresh();
      } catch (err) {
        showToast(`删除失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
    }
  });

  formEl?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const seedRaw = val('#dna-seed');
    const payload = {
      confirm: true,
      id: val('#dna-id'),
      name: val('#dna-name'),
      scope: 'global',
      brand_kit_id: val('#dna-bk'),
      voice_persona: val('#dna-voice'),
      visual_lock: {
        style_prompt_prefix: val('#dna-prefix'),
        negative_prompt: val('#dna-neg'),
        aspect_ratio_default: '3:4',
        seed: seedRaw ? Number(seedRaw) : null,
        reference_asset_ids: [],
      },
      video_defaults: {
        renderer: val('#dna-renderer') || 'html_motion',
        transition: val('#dna-transition') || 'fade',
        bgm_asset_id: '',
        bgm_volume_db: -18.0,
      },
    };
    try {
      await postJSON('/api/style-dna/save', payload);
      showToast(`风格基因「${payload.name}」已保存`, 'ok');
      await refresh();
    } catch (err) {
      showToast(`保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  });

  void refresh();
  return {
    refresh,
    destroy: () => {
      disposed = true;
      host.innerHTML = '';
    },
  };
}
