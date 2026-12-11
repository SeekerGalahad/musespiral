/**
 * B3-S2 `#design` 多比例封面焦点裁切面板（正典=WaveB3 §3.5.3-1 / §四 B3-S2）。
 *
 * 本块只背面板 DOM 与提交编排；画幅/裁切纯函数、源图读面与既有组件装载器在兄弟块
 * `design_cover_geometry.ts`（守单文件 ≤400 行，总览 §四.2）。裁切引擎本体不重写：
 * 复用 `assets/cover-cropper.js`（`window.CoverCropper.mountInline`）。
 *
 * 素材库源图先经 `POST /api/action/insert_media` 落进文章 `media/`（`/api/action/cover`
 * 的 `image` 只接受工作区相对路径——与素材抽屉既有两步链同口径），正文已用图直接复用。
 */
import { postJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import {
  RATIO_PRESETS,
  buildCoverRequest,
  confirmGate,
  cropPreviewStyle,
  isValidCrop,
  listArticleImages,
  listMaterialImages,
  loadCoverCropper,
  presetOf,
  type CoverCropperCore,
  type CropRect,
  type RatioPreset,
} from './design_cover_geometry';
import './design_workbench.css';

export * from './design_cover_geometry';

export interface CoverCropperOptions {
  getArticle: () => string;
}

export interface CoverCropperHandle {
  refresh: () => Promise<void>;
  destroy: () => void;
}

/**
 * 在给定宿主内挂载多比例裁切面板：源图列表 + 画幅切换 + 焦点框 + 五比例 CSS 预览 +
 * 「生成并设为文章封面」。
 */
export function mountCoverCropper(host: HTMLElement, opts: CoverCropperOptions): CoverCropperHandle {
  host.innerHTML = `
    <div class="dv-cc">
      <div class="dv-cc-sources">
        <div class="dv-wb-cap">源图</div>
        <div class="dv-cc-src-list" data-dvcc="srcs"><p class="muted">载入中…</p></div>
      </div>
      <div class="dv-cc-main">
        <div class="action-row dv-cc-ratios" role="group" aria-label="目标画幅">
          ${RATIO_PRESETS.map((p, i) => `<button type="button" class="chip${i === 0 ? ' is-active' : ''}" data-dvcc-ratio="${p.id}">${escHtml(p.label)}</button>`).join('')}
        </div>
        <div class="dv-cc-stage" data-dvcc="stage"><p class="muted">先在上方选一张源图</p></div>
        <div class="action-row dv-cc-acts">
          <button class="btn" type="button" data-dvcc="reset">复位居中</button>
          <button class="btn btn-primary" type="button" data-dvcc="apply">生成并设为文章封面</button>
        </div>
        <p class="action-hint" data-dvcc="hint"></p>
      </div>
      <div class="dv-cc-previews">
        <div class="dv-wb-cap">多比例预览</div>
        <div class="dv-cc-preview-grid" data-dvcc="previews"></div>
      </div>
    </div>`;

  const el = <T extends Element = HTMLElement>(key: string): T | null =>
    host.querySelector<T>(`[data-dvcc="${key}"]`);
  const srcsEl = el('srcs');
  const stageEl = el('stage');
  const previewsEl = el('previews');
  const hintEl = el('hint');
  const resetBtn = el<HTMLButtonElement>('reset');
  const applyBtn = el<HTMLButtonElement>('apply');

  let preset: RatioPreset = RATIO_PRESETS[0];
  let sourceUrl = '';
  let sourceDesc = '';
  let sourceImageRel = '';
  let sourceMaterialId = '';
  let core: CoverCropperCore | null = null;
  let crop: CropRect | null = null;
  let destroyed = false;

  const renderPreviews = (): void => {
    if (!previewsEl) return;
    if (!sourceUrl || !crop) {
      previewsEl.innerHTML = '<p class="muted">选图后显示各比例取景</p>';
      return;
    }
    const style = cropPreviewStyle(crop);
    previewsEl.innerHTML = RATIO_PRESETS.map((p) => {
      const bg = `background-image:url("${escHtml(sourceUrl)}")`
        + `;background-size:${style['background-size']}`
        + `;background-position:${style['background-position']}`
        + ';background-repeat:no-repeat';
      return `<figure class="dv-cc-preview${p.id === preset.id ? ' is-active' : ''}">`
        + `<div class="dv-cc-preview-box" style="--dvcc-ar:${p.w}/${p.h};${bg}" aria-label="${escHtml(p.label)} 预览"></div>`
        + `<figcaption>${escHtml(p.label)}</figcaption></figure>`;
    }).join('');
  };

  const hint = (): void => {
    if (!hintEl) return;
    hintEl.textContent = preset.platform === 'mp'
      ? '公众号封面会写回 frontmatter.cover；其余平台只落图（服务端口径），可在发布中心打包时取用。'
      : `该画幅落 ${preset.platform} 平台文件 cover.${preset.platform}.png（不写回 frontmatter.cover）。`;
  };

  const mountCore = (url: string): void => {
    if (!stageEl) return;
    core?.destroy();
    core = null;
    crop = null;
    stageEl.innerHTML = '';
    void loadCoverCropper()
      .then((api) => {
        if (destroyed || !stageEl) return;
        core = api.mountInline(stageEl, {
          imageUrl: url,
          platform: preset.platform,
          onChange: (c) => {
            crop = c;
            renderPreviews();
            if (applyBtn) applyBtn.disabled = !isValidCrop(c);
          },
        });
        renderPreviews();
      })
      .catch((err: unknown) => {
        stageEl.innerHTML = `<p class="action-hint">裁切组件装载失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
      });
  };

  const pickSource = (payload: {
    url: string;
    desc: string;
    imageRel?: string;
    materialId?: string;
  }): void => {
    sourceUrl = payload.url;
    sourceDesc = payload.desc;
    sourceImageRel = payload.imageRel ?? '';
    sourceMaterialId = payload.materialId ?? '';
    for (const b of Array.from(srcsEl?.querySelectorAll<HTMLElement>('[data-dvcc-src]') ?? [])) {
      b.classList.toggle('is-active', b.getAttribute('data-dvcc-src') === payload.desc);
    }
    mountCore(payload.url);
  };

  const loadSources = async (): Promise<void> => {
    if (!srcsEl) return;
    srcsEl.innerHTML = '<p class="muted">载入中…</p>';
    const [images, materials] = await Promise.all([
      listArticleImages(opts.getArticle()),
      listMaterialImages(),
    ]);
    if (destroyed || !srcsEl) return;
    if (!images.length && !materials.length) {
      srcsEl.innerHTML = '<p class="muted">暂无可用源图——先在文章插图或到素材库导入图片。</p>';
      return;
    }
    const cells: string[] = [];
    for (const rel of images) {
      cells.push(
        `<button type="button" class="dv-cc-src" data-dvcc-src="${escHtml(rel)}" data-dvcc-kind="article" data-dvcc-rel="${escHtml(rel)}">`
        + `<img loading="lazy" src="/media/${encodeURIComponent(rel)}" alt="">`
        + `<span>${escHtml(rel.split('/').pop() || rel)}</span></button>`,
      );
    }
    for (const m of materials) {
      const url = `/api/materials/file?id=${encodeURIComponent(m.id)}&variant=thumb`;
      cells.push(
        `<button type="button" class="dv-cc-src" data-dvcc-src="${escHtml(m.id)}" data-dvcc-kind="material" data-dvcc-mid="${escHtml(m.id)}">`
        + `<img loading="lazy" src="${escHtml(url)}" alt=""><span>${escHtml(m.title)}</span></button>`,
      );
    }
    srcsEl.innerHTML = cells.join('');
    srcsEl.querySelector<HTMLElement>('[data-dvcc-src]')?.click();
  };

  srcsEl?.addEventListener('click', (ev) => {
    const btn = (ev.target as Element | null)?.closest('[data-dvcc-src]');
    if (!btn) return;
    if (btn.getAttribute('data-dvcc-kind') === 'article') {
      const rel = btn.getAttribute('data-dvcc-rel') || '';
      pickSource({ url: `/media/${encodeURIComponent(rel)}`, desc: rel, imageRel: rel });
    } else {
      const mid = btn.getAttribute('data-dvcc-mid') || '';
      pickSource({
        url: `/api/materials/file?id=${encodeURIComponent(mid)}&variant=full`,
        desc: mid,
        materialId: mid,
      });
    }
  });

  for (const chip of Array.from(host.querySelectorAll<HTMLElement>('[data-dvcc-ratio]'))) {
    chip.addEventListener('click', () => {
      preset = presetOf(chip.getAttribute('data-dvcc-ratio') || '');
      for (const c of Array.from(host.querySelectorAll<HTMLElement>('[data-dvcc-ratio]'))) {
        c.classList.toggle('is-active', c === chip);
      }
      hint();
      if (core) {
        core.setPlatform(preset.platform);
        crop = core.getCrop();
      }
      renderPreviews();
    });
  }

  resetBtn?.addEventListener('click', () => {
    core?.reset();
    crop = core?.getCrop() ?? null;
    renderPreviews();
  });

  applyBtn?.addEventListener('click', () => {
    void (async () => {
      const article = opts.getArticle();
      if (!article) return showToast('先选择文章', 'err');
      if (!sourceUrl) return showToast('先选一张源图', 'err');
      const current = core?.getCrop() ?? crop;
      if (!isValidCrop(current)) return showToast('裁切框无效（拖拽或点复位居中）', 'err');
      const ok = await confirmGate(
        '生成封面',
        `将按 ${preset.label} 裁切生成封面（${sourceDesc}）。`
          + (preset.platform === 'mp' ? '会写回 frontmatter.cover。' : '仅落图，不写回 frontmatter。'),
        '生成封面',
      );
      if (!ok) return;
      if (applyBtn) applyBtn.disabled = true;
      try {
        let imageRel = sourceImageRel;
        if (!imageRel && sourceMaterialId) {
          const ins = await postJSON<{ rel?: string }>('/api/action/insert_media', {
            confirm: true,
            id: sourceMaterialId,
            path: article,
          });
          imageRel = String(ins.rel || '');
          if (!imageRel) throw new Error('素材落进文章目录后未返回相对路径');
        }
        const res = await postJSON<{ ok?: boolean; cover?: string; error?: string }>(
          '/api/action/cover',
          buildCoverRequest({ article, preset, imageRel, crop: current }),
        );
        if (res && res.ok === false) throw new Error(res.error || '封面生成失败');
        showToast(
          preset.platform === 'mp'
            ? `封面已更新（${preset.w}×${preset.h}）`
            : `已生成 cover.${preset.platform}.png（${preset.w}×${preset.h}）`,
          'ok',
        );
      } catch (err) {
        showToast(`封面生成失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (applyBtn) applyBtn.disabled = false;
      }
    })();
  });

  hint();
  renderPreviews();
  void loadSources();

  return {
    refresh: async () => {
      if (!destroyed) await loadSources();
    },
    destroy: () => {
      destroyed = true;
      core?.destroy();
      core = null;
      host.innerHTML = '';
    },
  };
}
