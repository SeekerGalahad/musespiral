/**
 * B1-3 懒加载多模态与编审工作流面板客户端（Wave 4 B5 + Wave 5 B6-1/B6-2）。
 *
 * 按需动态导入，绝不进入首屏 `dist/app.js`；所有写端点均显式携带 `confirm: true`
 * （遵循 API 契约 §1.2 全局人审闸门）。
 */

import { getJSON, postJSON, waitForJob, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { on as sseOn } from '../core/sse';
import type { EditorialAnnotation } from '../editor/annotations';

export interface CitationsPayload {
  ok: boolean;
  article?: string;
  citations: Array<{
    key: string;
    material_id: string;
    resolved: boolean;
    title?: string;
    timestamp?: string | null;
    lines?: number[];
  }>;
  unresolved?: string[];
}

export interface EditorialLatestPayload {
  ok: boolean;
  exists?: boolean;
  stale?: boolean;
  run_id?: string;
  article?: string;
  annotations?: EditorialAnnotation[];
  slop_score?: number | null;
}

export interface XhsDeckPayload {
  ok: boolean;
  exists: boolean;
  article: string;
  deck: Record<string, unknown> | null;
  slides: Array<Record<string, unknown>>;
}

export interface VideoStatusPayload {
  ok: boolean;
  exists?: boolean;
  article?: string;
  storyboard?: Record<string, unknown> | null;
  mp4_exists?: boolean;
  mp4_path?: string | null;
  duration_sec?: number | null;
}

function enc(value: string): string {
  return encodeURIComponent(value);
}

/** GET /api/article/citations?article=<rel> */
export function fetchCitations(
  article: string,
  opts?: RequestOptions,
): Promise<CitationsPayload> {
  return getJSON<CitationsPayload>(`/api/article/citations?article=${enc(article)}`, {
    abortKey: 'article:citations',
    ...opts,
  });
}

/** GET /api/editorial/latest?article=<rel> */
export function fetchEditorialLatest(
  article: string,
  opts?: RequestOptions,
): Promise<EditorialLatestPayload> {
  return getJSON<EditorialLatestPayload>(`/api/editorial/latest?article=${enc(article)}`, {
    abortKey: 'article:editorial-latest',
    ...opts,
  });
}

/** POST /api/action/editorial_review {confirm:true, article, roles?, persona?, material_ids?} */
export async function startEditorialReview(
  article: string,
  params: {
    roles?: string[];
    persona?: string;
    material_ids?: string[];
    wait?: boolean;
  } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  const { wait = false, ...rest } = params;
  const res = await postJSON<Record<string, unknown>>(
    '/api/action/editorial_review',
    { confirm: true, article, ...rest },
    opts,
  );
  if (wait && typeof res.job_id === 'string') {
    return waitForJob(res.job_id);
  }
  return res;
}

/** POST /api/editorial/resolve {confirm:true, article, id, resolution} */
export function resolveEditorialAnnotation(
  article: string,
  id: string,
  resolution: 'accepted' | 'rejected' | 'dismissed' | 'open',
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/editorial/resolve',
    { confirm: true, article, id, resolution },
    opts,
  );
}

/** GET /api/xhs_deck?article=<rel> */
export function fetchXhsDeck(
  article: string,
  opts?: RequestOptions,
): Promise<XhsDeckPayload> {
  return getJSON<XhsDeckPayload>(`/api/xhs_deck?article=${enc(article)}`, {
    abortKey: 'article:xhs-deck',
    ...opts,
  });
}

/** POST /api/xhs_deck/build {confirm:true, article, mode?, theme?, ratio?, brand?, slides?} */
export function buildXhsDeck(
  article: string,
  params: {
    mode?: 'deterministic' | 'ai';
    theme?: string;
    ratio?: string;
    brand?: Record<string, unknown>;
    slides?: Array<Record<string, unknown>>;
  } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/xhs_deck/build',
    { confirm: true, article, ...params },
    opts,
  );
}

/** POST /api/xhs_deck/render {confirm:true, article, theme?, ratio?} */
export async function renderXhsDeck(
  article: string,
  params: { theme?: string; ratio?: string; wait?: boolean } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  const { wait = false, ...rest } = params;
  const res = await postJSON<Record<string, unknown>>(
    '/api/xhs_deck/render',
    { confirm: true, article, ...rest },
    opts,
  );
  if (wait && typeof res.job_id === 'string') {
    return waitForJob(res.job_id);
  }
  return res;
}

/** POST /api/xhs_deck/render_slide {confirm:true, article, slide_id, ...} */
export function renderXhsSlide(
  article: string,
  slideId: string,
  params: Record<string, unknown> = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/xhs_deck/render_slide',
    { confirm: true, article, slide_id: slideId, ...params },
    opts,
  );
}

/** GET /api/video/status?article=<rel> */
export function fetchVideoStatus(
  article: string,
  opts?: RequestOptions,
): Promise<VideoStatusPayload> {
  return getJSON<VideoStatusPayload>(`/api/video/status?article=${enc(article)}`, {
    abortKey: 'article:video-status',
    ...opts,
  });
}

/** POST /api/action/video_render {confirm:true, article, ratio?, theme?, voice?, rate?} */
export async function startVideoRender(
  article: string,
  params: {
    ratio?: '16:9' | '9:16';
    theme?: string;
    voice?: string;
    rate?: string;
    wait?: boolean;
  } = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  const { wait = false, ...rest } = params;
  const res = await postJSON<Record<string, unknown>>(
    '/api/action/video_render',
    { confirm: true, article, ...rest },
    opts,
  );
  if (wait && typeof res.job_id === 'string') {
    return waitForJob(res.job_id);
  }
  return res;
}

/** POST /api/video/attach {confirm:true, article, ...} */
export function attachVideoToArticle(
  article: string,
  params: Record<string, unknown> = {},
  opts?: RequestOptions,
): Promise<Record<string, unknown>> {
  return postJSON<Record<string, unknown>>(
    '/api/video/attach',
    { confirm: true, article, ...params },
    opts,
  );
}

export interface EditorialPanelOptions {
  onJumpLine?: (line: number) => void;
  onApplyAnnotation?: (ann: EditorialAnnotation) => Promise<void> | void;
}

/**
 * 在 `#panel-editorial` 挂载对抗式编审委员会与引用卡检视器。
 */
export function mountEditorialPanel(
  host: HTMLElement | null,
  articlePath: string,
  opts: EditorialPanelOptions = {},
): () => void {
  if (!host || !articlePath) return () => {};
  let disposed = false;
  let unsubSse: Array<() => void> = [];

  host.innerHTML = `
    <div class="action-group" id="ed-board-group">
      <div class="action-row">
        <h3 class="action-title">编审委员会</h3>
        <span class="badge queued" id="ed-board-slop" hidden></span>
        <button class="btn btn-primary" id="ed-board-run" type="button" style="margin-left:auto">发起对抗编审</button>
      </div>
      <p class="action-hint" id="ed-board-status">三角色并行审校（结构/事实/读者视角），输出可裁决批注与 Slop 评分。</p>
      <div id="ed-board-list"></div>
    </div>
    <div class="action-group" id="ed-cite-group">
      <div class="action-row">
        <h3 class="action-title">引用卡</h3>
        <button class="btn btn-ghost" id="ed-cite-refresh" type="button" style="margin-left:auto">刷新</button>
      </div>
      <div id="ed-cite-list"><p class="action-hint">加载中…</p></div>
    </div>
  `;

  const runBtn = host.querySelector<HTMLButtonElement>('#ed-board-run');
  const statusEl = host.querySelector<HTMLElement>('#ed-board-status');
  const slopEl = host.querySelector<HTMLElement>('#ed-board-slop');
  const listEl = host.querySelector<HTMLElement>('#ed-board-list');
  const citeListEl = host.querySelector<HTMLElement>('#ed-cite-list');
  const citeRefreshBtn = host.querySelector<HTMLButtonElement>('#ed-cite-refresh');

  let latestAnnotations: EditorialAnnotation[] = [];

  const renderAnnotations = (payload: EditorialLatestPayload) => {
    if (disposed || !listEl || !slopEl || !statusEl) return;
    const anns = Array.isArray(payload.annotations) ? payload.annotations : [];
    latestAnnotations = anns;
    if (typeof payload.slop_score === 'number') {
      slopEl.hidden = false;
      slopEl.textContent = `Slop ${payload.slop_score}`;
      slopEl.className = `badge ${payload.slop_score >= 60 ? 'fail' : payload.slop_score >= 30 ? 'warn' : 'pass'}`;
    } else {
      slopEl.hidden = true;
    }
    if (!payload.exists && anns.length === 0) {
      listEl.innerHTML = '<p class="action-hint">暂无编审记录，点击「发起对抗编审」开始。</p>';
      return;
    }
    const staleHtml = payload.stale
      ? '<p class="badge warn" role="status">正文已修改，当前编审结果可能过期</p>'
      : '';
    listEl.innerHTML =
      staleHtml +
      (anns.length
        ? anns
            .map((a, idx) => {
              const resState = String(a.resolution ?? 'open');
              const lineLabel =
                a.line_start === a.line_end
                  ? `第 ${a.line_start} 行`
                  : `第 ${a.line_start}–${a.line_end} 行`;
              const repl = a.suggested_replacement
                ? `<div class="action-hint">建议改写：<code>${escHtml(a.suggested_replacement)}</code></div>`
                : '';
              return `<div class="annot-row" data-ed-idx="${idx}">
                <div class="annot-meta">
                  <span class="badge">${escHtml(a.role || 'reviewer')}</span>
                  <b>${escHtml(lineLabel)}</b>
                  <span class="badge ${resState === 'accepted' ? 'pass' : resState === 'rejected' ? 'fail' : 'queued'}">${escHtml(resState)}</span>
                </div>
                <div>${escHtml(a.comment)}</div>
                ${repl}
                <div class="annot-ops">
                  ${a.line_start ? `<button class="btn btn-ghost" type="button" data-ed-jump="${a.line_start}">定位</button>` : ''}
                  ${a.suggested_replacement ? `<button class="btn btn-primary" type="button" data-ed-apply="${escHtml(a.id)}">应用建议</button>` : ''}
                  <button class="btn" type="button" data-ed-res="accepted" data-ed-id="${escHtml(a.id)}">采纳</button>
                  <button class="btn" type="button" data-ed-res="rejected" data-ed-id="${escHtml(a.id)}">拒绝</button>
                  <button class="btn btn-ghost" type="button" data-ed-res="dismissed" data-ed-id="${escHtml(a.id)}">忽略</button>
                </div>
              </div>`;
            })
            .join('')
        : '<p class="action-hint">本轮编审未发现问题。</p>');
  };

  const renderCitations = (payload: CitationsPayload) => {
    if (disposed || !citeListEl) return;
    const items = Array.isArray(payload.citations) ? payload.citations : [];
    const unresolved = Array.isArray(payload.unresolved) ? payload.unresolved : [];
    const unresHtml = unresolved.length
      ? `<p class="badge warn">未解析引用：${unresolved.map((u) => escHtml(u)).join('、')}</p>`
      : '';
    citeListEl.innerHTML =
      unresHtml +
      (items.length
        ? items
            .map((c) => {
              const lines = Array.isArray(c.lines) && c.lines.length ? `第 ${c.lines.join(', ')} 行` : '';
              const firstLine = Array.isArray(c.lines) && c.lines.length ? c.lines[0] : 0;
              return `<div class="annot-row">
                <div class="annot-meta">
                  <span class="badge ${c.resolved ? 'pass' : 'warn'}">${escHtml(c.key)}</span>
                  <b>${escHtml(c.title || c.material_id)}</b>
                  ${c.timestamp ? `<span class="badge queued">${escHtml(c.timestamp)}</span>` : ''}
                  <span class="muted">${escHtml(lines)}</span>
                  ${firstLine ? `<button class="btn btn-ghost" type="button" data-ed-jump="${firstLine}" style="margin-left:auto">跳转</button>` : ''}
                </div>
              </div>`;
            })
            .join('')
        : '<p class="action-hint">正文暂无 [@src_id] / [@vid_id#mm:ss] 引用。</p>');
  };

  const refresh = async () => {
    try {
      const [ed, cites] = await Promise.all([
        fetchEditorialLatest(articlePath),
        fetchCitations(articlePath),
      ]);
      renderAnnotations(ed);
      renderCitations(cites);
    } catch (err) {
      if (!disposed && statusEl) {
        statusEl.textContent = `加载失败：${err instanceof Error ? err.message : String(err)}`;
      }
    }
  };

  if (runBtn) {
    runBtn.onclick = async () => {
      runBtn.disabled = true;
      if (statusEl) statusEl.textContent = '正在执行三角色对抗编审…';
      try {
        await startEditorialReview(articlePath, { wait: true });
        if (!disposed) {
          if (statusEl) statusEl.textContent = '编审完成。';
          showToast('对抗编审已完成', 'ok');
          await refresh();
        }
      } catch (err) {
        if (!disposed) {
          const msg = err instanceof Error ? err.message : String(err);
          if (statusEl) statusEl.textContent = `编审失败：${msg}`;
          showToast(`编审失败：${msg}`, 'err');
        }
      } finally {
        if (!disposed) runBtn.disabled = false;
      }
    };
  }

  if (citeRefreshBtn) {
    citeRefreshBtn.onclick = () => {
      void fetchCitations(articlePath).then(renderCitations).catch(() => {});
    };
  }

  host.onclick = async (e) => {
    const target = e.target as HTMLElement | null;
    if (!target) return;
    const jumpBtn = target.closest<HTMLElement>('[data-ed-jump]');
    if (jumpBtn && opts.onJumpLine) {
      const ln = Number(jumpBtn.getAttribute('data-ed-jump') || 0);
      if (ln > 0) opts.onJumpLine(ln);
      return;
    }
    const resBtn = target.closest<HTMLButtonElement>('[data-ed-res]');
    if (resBtn) {
      const id = resBtn.getAttribute('data-ed-id') || '';
      const resolution = resBtn.getAttribute('data-ed-res') as 'accepted' | 'rejected' | 'dismissed';
      resBtn.disabled = true;
      try {
        await resolveEditorialAnnotation(articlePath, id, resolution);
        await refresh();
      } catch (err) {
        showToast(`裁决失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        resBtn.disabled = false;
      }
      return;
    }
    const applyBtn = target.closest<HTMLButtonElement>('[data-ed-apply]');
    if (applyBtn && opts.onApplyAnnotation) {
      const id = applyBtn.getAttribute('data-ed-id') || '';
      const ann = latestAnnotations.find((a) => a.id === id);
      if (ann) {
        applyBtn.disabled = true;
        try {
          await opts.onApplyAnnotation(ann);
          showToast('已应用编审建议', 'ok');
        } catch (err) {
          showToast(`应用失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        } finally {
          applyBtn.disabled = false;
        }
      }
    }
  };

  unsubSse.push(
    sseOn('editorial.reviewer_done', (data) => {
      if (disposed || String(data.article ?? '') !== articlePath) return;
      if (statusEl) statusEl.textContent = `角色 ${String(data.role ?? '')} 审校完成…`;
    }),
    sseOn('editorial.done', (data) => {
      if (disposed || String(data.article ?? '') !== articlePath) return;
      void refresh();
    }),
  );

  void refresh();

  return () => {
    disposed = true;
    for (const u of unsubSse) u();
    unsubSse = [];
  };
}

/**
 * 在 `#panel-multimodal` 挂载小红书 3:4 多页图卡 Deck 与确定性讲解视频面板。
 */
export function mountMultimodalPanel(
  host: HTMLElement | null,
  articlePath: string,
): () => void {
  if (!host || !articlePath) return () => {};
  let disposed = false;

  host.innerHTML = `
    <div class="action-group" id="mm-xhs-group">
      <div class="action-row">
        <h3 class="action-title">小红书 3:4 图卡 Deck</h3>
        <select class="input" id="mm-xhs-mode" aria-label="生成模式" style="width:auto">
          <option value="deterministic">确定性拆卡</option>
          <option value="ai">AI 拆卡</option>
        </select>
        <select class="input" id="mm-xhs-theme" aria-label="视觉主题" style="width:auto">
          <option value="lapis">lapis</option>
          <option value="warm">warm</option>
          <option value="ink">ink</option>
        </select>
      </div>
      <div class="action-row" style="margin-top:8px">
        <button class="btn" id="mm-xhs-build" type="button">生成/重建大纲</button>
        <button class="btn btn-primary" id="mm-xhs-render" type="button">批量渲染 3:4 图卡</button>
      </div>
      <p class="action-hint" id="mm-xhs-status">读取中…</p>
      <div id="mm-xhs-slides" class="vgrid"></div>
    </div>
    <div class="action-group" id="mm-video-group">
      <div class="action-row">
        <h3 class="action-title">确定性讲解视频</h3>
        <select class="input" id="mm-vid-ratio" aria-label="视频画幅" style="width:auto">
          <option value="16:9">16:9 横屏</option>
          <option value="9:16">9:16 竖屏</option>
        </select>
        <select class="input" id="mm-vid-theme" aria-label="视频主题" style="width:auto">
          <option value="lapis">lapis</option>
          <option value="warm">warm</option>
          <option value="ink">ink</option>
        </select>
      </div>
      <div class="action-row" style="margin-top:8px">
        <button class="btn btn-primary" id="mm-vid-render" type="button">合成讲解视频</button>
        <button class="btn" id="mm-vid-attach" type="button" hidden>绑定到文章 (frontmatter.media)</button>
      </div>
      <p class="action-hint" id="mm-vid-status">读取中…</p>
      <div id="mm-vid-preview"></div>
    </div>
  `;

  const xhsStatus = host.querySelector<HTMLElement>('#mm-xhs-status');
  const xhsSlides = host.querySelector<HTMLElement>('#mm-xhs-slides');
  const xhsMode = host.querySelector<HTMLSelectElement>('#mm-xhs-mode');
  const xhsTheme = host.querySelector<HTMLSelectElement>('#mm-xhs-theme');
  const xhsBuildBtn = host.querySelector<HTMLButtonElement>('#mm-xhs-build');
  const xhsRenderBtn = host.querySelector<HTMLButtonElement>('#mm-xhs-render');

  const vidStatus = host.querySelector<HTMLElement>('#mm-vid-status');
  const vidPreview = host.querySelector<HTMLElement>('#mm-vid-preview');
  const vidRatio = host.querySelector<HTMLSelectElement>('#mm-vid-ratio');
  const vidTheme = host.querySelector<HTMLSelectElement>('#mm-vid-theme');
  const vidRenderBtn = host.querySelector<HTMLButtonElement>('#mm-vid-render');
  const vidAttachBtn = host.querySelector<HTMLButtonElement>('#mm-vid-attach');

  const renderXhs = (payload: XhsDeckPayload) => {
    if (disposed || !xhsStatus || !xhsSlides) return;
    if (!payload.exists && (!payload.slides || !payload.slides.length)) {
      xhsStatus.textContent = '尚未生成图卡大纲，点击「生成/重建大纲」。';
      xhsSlides.innerHTML = '';
      return;
    }
    const slides = Array.isArray(payload.slides) ? payload.slides : [];
    xhsStatus.textContent = `共 ${slides.length} 张图卡（比例 3:4）`;
    xhsSlides.innerHTML = slides
      .map((s) => {
        const sid = String(s.slide_id ?? '');
        const title = String(s.title ?? sid);
        const pngUrl = typeof s.png_url === 'string' ? s.png_url : '';
        const overflow = Boolean(s.overflow_warn);
        return `<div class="annot-row">
          <div class="annot-meta">
            <b>${escHtml(title)}</b>
            ${overflow ? '<span class="badge warn">字数溢出</span>' : ''}
            <button class="btn btn-ghost" type="button" data-xhs-slide="${escHtml(sid)}" style="margin-left:auto">重绘单卡</button>
          </div>
          ${pngUrl ? `<img src="${escHtml(pngUrl)}" alt="${escHtml(title)}" style="max-width:180px;border-radius:6px;margin-top:6px">` : '<p class="action-hint">尚未渲染 PNG</p>'}
        </div>`;
      })
      .join('');
  };

  const renderVideo = (payload: VideoStatusPayload) => {
    if (disposed || !vidStatus || !vidPreview || !vidAttachBtn) return;
    const mp4Exists = Boolean(payload.mp4_exists);
    vidAttachBtn.hidden = !mp4Exists;
    if (!payload.exists && !mp4Exists) {
      vidStatus.textContent = '尚未生成讲解视频，点击「合成讲解视频」开始。';
      vidPreview.innerHTML = '';
      return;
    }
    const dur = typeof payload.duration_sec === 'number' ? `${payload.duration_sec.toFixed(1)}s` : '';
    vidStatus.textContent = mp4Exists
      ? `视频已生成 ${dur ? `· 时长 ${dur}` : ''}`
      : '已存在分镜，尚未合成 MP4。';
    if (mp4Exists && payload.mp4_path) {
      const url = `/api/file?path=${encodeURIComponent(payload.mp4_path)}`;
      vidPreview.innerHTML = `<video controls preload="metadata" src="${escHtml(url)}" style="width:100%;max-width:420px;border-radius:8px;margin-top:8px"></video>`;
    } else {
      vidPreview.innerHTML = '';
    }
  };

  const refresh = async () => {
    try {
      const [deck, vid] = await Promise.all([
        fetchXhsDeck(articlePath),
        fetchVideoStatus(articlePath),
      ]);
      renderXhs(deck);
      renderVideo(vid);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (!disposed && xhsStatus) xhsStatus.textContent = `加载失败：${msg}`;
    }
  };

  if (xhsBuildBtn) {
    xhsBuildBtn.onclick = async () => {
      xhsBuildBtn.disabled = true;
      try {
        const res = await buildXhsDeck(articlePath, {
          mode: (xhsMode?.value as 'deterministic' | 'ai') || 'deterministic',
          theme: xhsTheme?.value || 'lapis',
        });
        renderXhs({
          ok: true,
          exists: true,
          article: articlePath,
          deck: (res.deck as Record<string, unknown>) ?? null,
          slides: Array.isArray(res.slides) ? (res.slides as Array<Record<string, unknown>>) : [],
        });
        showToast('图卡大纲已生成', 'ok');
      } catch (err) {
        showToast(`生成大纲失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) xhsBuildBtn.disabled = false;
      }
    };
  }

  if (xhsRenderBtn) {
    xhsRenderBtn.onclick = async () => {
      xhsRenderBtn.disabled = true;
      if (xhsStatus) xhsStatus.textContent = '正在批量渲染 3:4 图卡…';
      try {
        await renderXhsDeck(articlePath, { theme: xhsTheme?.value || 'lapis', wait: true });
        showToast('图卡批量渲染完成', 'ok');
        await refresh();
      } catch (err) {
        showToast(`渲染失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) xhsRenderBtn.disabled = false;
      }
    };
  }

  if (xhsSlides) {
    xhsSlides.onclick = async (e) => {
      const btn = (e.target as HTMLElement | null)?.closest<HTMLButtonElement>('[data-xhs-slide]');
      if (!btn) return;
      const sid = btn.getAttribute('data-xhs-slide') || '';
      btn.disabled = true;
      try {
        await renderXhsSlide(articlePath, sid);
        showToast(`单卡 ${sid} 重绘完成`, 'ok');
        await refresh();
      } catch (err) {
        showToast(`重绘失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) btn.disabled = false;
      }
    };
  }

  if (vidRenderBtn) {
    vidRenderBtn.onclick = async () => {
      vidRenderBtn.disabled = true;
      if (vidStatus) vidStatus.textContent = '正在合成讲解视频（TTS + 帧渲染 + FFmpeg）…';
      try {
        await startVideoRender(articlePath, {
          ratio: (vidRatio?.value as '16:9' | '9:16') || '16:9',
          theme: vidTheme?.value || 'lapis',
          wait: true,
        });
        showToast('讲解视频合成完成', 'ok');
        await refresh();
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        if (vidStatus) vidStatus.textContent = `合成失败：${msg}`;
        showToast(`合成失败：${msg}`, 'err');
      } finally {
        if (!disposed) vidRenderBtn.disabled = false;
      }
    };
  }

  if (vidAttachBtn) {
    vidAttachBtn.onclick = async () => {
      vidAttachBtn.disabled = true;
      try {
        await attachVideoToArticle(articlePath, { add_chapters: true });
        showToast('已绑定视频到文章 frontmatter.media', 'ok');
      } catch (err) {
        showToast(`绑定失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        if (!disposed) vidAttachBtn.disabled = false;
      }
    };
  }

  void refresh();

  return () => {
    disposed = true;
  };
}
