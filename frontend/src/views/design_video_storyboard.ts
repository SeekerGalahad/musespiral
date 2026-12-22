/**
 * 轨道 C3：讲解视频分镜前置预览与逐卡微调编辑器（挂载于 design_video_panel 步骤 1）。
 *
 * 对接：
 *  - GET  /api/video/storyboard?article=<rel>&ratio=&theme=
 *  - POST /api/video/storyboard/override { confirm: true, article, slides }
 *
 * 严守红线：微调仅写入 `<slug>.video/storyboard_override.json`，绝不修改原文章 `.md`。
 */
import { getJSON, postJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';

export interface StoryboardPreviewSlide {
  index: number;
  slide_id: string;
  kind: string;
  title: string;
  speech_text: string;
  visual_bullets: string[];
  est_duration_sec: number;
  min_duration_sec: number;
  emphasis_mode: 'normal' | 'highlight' | 'minimal';
  enabled: boolean;
}

export interface StoryboardPreviewResponse {
  ok: boolean;
  article: string;
  title: string;
  ratio: string;
  theme: string;
  has_override: boolean;
  est_total_duration_sec: number;
  slides: StoryboardPreviewSlide[];
  unmapped_count: number;
  style_dna_id?: string | null;
  style_dna_defaults?: {
    renderer?: string;
    transition?: string;
    bgm_asset_id?: string;
    bgm_volume_db?: number;
  };
}

export interface StoryboardEditorOptions {
  getArticle: () => string;
  getRatio: () => string;
  getTheme: () => string;
  onDefaultsLoaded?: (defaults: NonNullable<StoryboardPreviewResponse['style_dna_defaults']>) => void;
}

export interface StoryboardEditorHandle {
  load: () => Promise<void>;
  clear: () => void;
}

export function mountStoryboardEditor(
  host: HTMLElement,
  opts: StoryboardEditorOptions,
): StoryboardEditorHandle {
  host.innerHTML = `
    <div class="dv-sb-wrap" style="padding:8px 0">
      <div class="action-row" style="margin-bottom:8px;gap:8px">
        <button type="button" class="btn" data-sb="load">预览分镜</button>
        <button type="button" class="btn btn-primary" data-sb="save" disabled>保存分镜微调</button>
        <span class="action-hint" data-sb="meta">点击「预览分镜」在不触发 TTS 的前提下查看并微调每卡口播与停留时长。</span>
      </div>
      <div data-sb="list" style="display:flex;flex-direction:column;gap:8px"></div>
    </div>
  `;

  const loadBtn = host.querySelector<HTMLButtonElement>('[data-sb="load"]');
  const saveBtn = host.querySelector<HTMLButtonElement>('[data-sb="save"]');
  const metaEl = host.querySelector<HTMLElement>('[data-sb="meta"]');
  const listEl = host.querySelector<HTMLElement>('[data-sb="list"]');
  let currentSlides: StoryboardPreviewSlide[] = [];

  const renderSlides = (res: StoryboardPreviewResponse): void => {
    currentSlides = Array.isArray(res.slides) ? res.slides : [];
    if (saveBtn) saveBtn.disabled = currentSlides.length === 0;
    const dnaBadge = res.style_dna_id ? ` · 绑定基因 ${res.style_dna_id}` : '';
    const ovBadge = res.has_override ? ' · 已含微调' : '';
    if (metaEl) {
      metaEl.textContent =
        `共 ${currentSlides.length} 卡 · 预估总时长 ${res.est_total_duration_sec.toFixed(1)}s${ovBadge}${dnaBadge}（微调不改原文 .md）`;
    }
    if (!listEl) return;
    if (!currentSlides.length) {
      listEl.innerHTML = '<p class="action-hint">未切出有效分镜卡。</p>';
      return;
    }
    listEl.innerHTML = currentSlides.map((s) => `
      <div class="dv-sb-card" data-sb-id="${escHtml(s.slide_id)}" style="border:1px solid var(--line);border-radius:8px;padding:10px">
        <div class="action-row" style="gap:8px;margin-bottom:6px;flex-wrap:wrap">
          <label style="display:inline-flex;align-items:center;gap:4px">
            <input type="checkbox" data-sb-field="enabled"${s.enabled ? ' checked' : ''}>
            <strong>${escHtml(s.slide_id)} · ${escHtml(s.title)}</strong>
          </label>
          <span class="badge">${escHtml(s.kind)}</span>
          <span class="muted" style="font-size:12px">预估 ${s.est_duration_sec.toFixed(1)}s</span>
          <label style="margin-left:auto;display:inline-flex;align-items:center;gap:4px;font-size:12px">
            <span>最小停留(s)</span>
            <input class="input" type="number" step="0.5" min="0" max="60" data-sb-field="min_duration_sec" value="${s.min_duration_sec > 0 ? s.min_duration_sec : ''}" placeholder="自动" style="width:74px">
          </label>
          <select class="input" data-sb-field="emphasis_mode" aria-label="高亮样式" style="width:auto">
            <option value="normal"${s.emphasis_mode === 'normal' ? ' selected' : ''}>常规</option>
            <option value="highlight"${s.emphasis_mode === 'highlight' ? ' selected' : ''}>重点高亮</option>
            <option value="minimal"${s.emphasis_mode === 'minimal' ? ' selected' : ''}>极简</option>
          </select>
        </div>
        <textarea class="input" rows="2" data-sb-field="speech_text" placeholder="口播文案（留空则静默展示）" style="width:100%">${escHtml(s.speech_text)}</textarea>
      </div>
    `).join('');
  };

  const load = async (): Promise<void> => {
    const article = opts.getArticle();
    if (!article) { showToast('请先在顶部选择目标文章', 'err'); return; }
    if (loadBtn) loadBtn.disabled = true;
    try {
      const qs = new URLSearchParams({
        article,
        ratio: opts.getRatio() || '16:9',
        theme: opts.getTheme() || 'lapis',
      });
      const res = await getJSON<StoryboardPreviewResponse>(`/api/video/storyboard?${qs.toString()}`);
      renderSlides(res);
      if (res.style_dna_defaults) opts.onDefaultsLoaded?.(res.style_dna_defaults);
    } catch (err) {
      showToast(`预览分镜失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (loadBtn) loadBtn.disabled = false;
    }
  };

  const save = async (): Promise<void> => {
    const article = opts.getArticle();
    if (!article || !listEl) return;
    const cards = Array.from(listEl.querySelectorAll<HTMLElement>('[data-sb-id]'));
    const slides = cards.map((card) => {
      const slide_id = card.getAttribute('data-sb-id') || '';
      const enabled = card.querySelector<HTMLInputElement>('[data-sb-field="enabled"]')?.checked ?? true;
      const speech_text = card.querySelector<HTMLTextAreaElement>('[data-sb-field="speech_text"]')?.value ?? '';
      const minRaw = (card.querySelector<HTMLInputElement>('[data-sb-field="min_duration_sec"]')?.value ?? '').trim();
      const emphasis_mode = card.querySelector<HTMLSelectElement>('[data-sb-field="emphasis_mode"]')?.value || 'normal';
      const entry: Record<string, unknown> = { slide_id, enabled, speech_text, emphasis_mode };
      if (minRaw !== '') entry.min_duration_sec = Number(minRaw);
      return entry;
    });
    if (saveBtn) saveBtn.disabled = true;
    try {
      await postJSON('/api/video/storyboard/override', { confirm: true, article, slides });
      showToast('分镜微调已保存（原文章未改动），下次合成自动生效', 'ok');
      await load();
    } catch (err) {
      showToast(`保存分镜微调失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (saveBtn) saveBtn.disabled = false;
    }
  };

  loadBtn?.addEventListener('click', () => { void load(); });
  saveBtn?.addEventListener('click', () => { void save(); });

  return {
    load,
    clear: () => {
      currentSlides = [];
      if (listEl) listEl.innerHTML = '';
      if (saveBtn) saveBtn.disabled = true;
    },
  };
}
