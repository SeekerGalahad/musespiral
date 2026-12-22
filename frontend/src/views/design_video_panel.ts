/**
 * B3-S4 `#design` 讲解视频试片工作台（正典=WaveB3 设计 2026-12-07 §3.5.3-4 / §四 B3-S4）。
 *
 * 100% Vite 懒加载块（由 `design_workbench.ts` 的 `registerDesignPanel('video')` 动态 import，
 * 不进首屏、不改 `views/design.js`）。四段式：控制条（画幅/主题/声线 + 🎬 合成）→
 * 试片区（`<video>` + 章节跳转）→ 分镜与风险诊断（默认折叠）→ 双出口。
 *
 * 视图模型与请求面在兄弟块 `design_video_model.ts`（守单文件 ≤400 行，总览 §四.2）。
 *
 * 硬性口径：
 *  - 合成完成绝不自动改正文：绑定只在用户点「📌 设为文章视频」并确认后调
 *    `POST /api/video/attach`（Done Criteria 1 前半句）。
 *  - 导出走 `GET /api/video/export?include_mp4=0`，浏览器直接下载——本块只拼 URL，
 *    **不碰** subprocess/ffmpeg（唯一出口 `infra/video_encode.py`；字幕烙帧是
 *    `core/video/frame_burn.py` 的 Pillow 纯内存路径）。
 *  - 主题默认继承 `style_lock.theme`（用户手改过就不再覆盖）；声线白名单取
 *    `book_audiobook.VOICE_OPTIONS`（`core/tts/voice.py VOICES` 前端镜像）。
 */
import { isAbortError, waitForJob } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { on as sseOn } from '../core/sse';
import { confirmGate } from './design_cover_geometry';
import { loadStyleLock } from './design_style_lock';
import { mediaUrl } from './multimodal_panel';
import { VOICE_OPTIONS } from './book_audiobook';
import {
  VIDEO_RATIO_OPTIONS, VIDEO_RENDER_MODE_OPTIONS, VIDEO_THEMES, VIDEO_TRANSITION_OPTIONS,
  attachVideoToArticle, chapterJumpTarget, formatClock, loadVideoStatus,
  normalizeVideoRatio, normalizeVideoTheme, normalizeVideoTransition, parseVideoStatus, sameArticle,
  submitVideoRender, videoExportPath, videoJobSummary, videoStatusSummary,
  type VideoStatusView,
} from './design_video_model';
import { mountStoryboardEditor } from './design_video_storyboard';
import './design_video_panel.css';

export * from './design_video_model';

export interface VideoPanelOptions { getArticle: () => string }
export interface VideoPanelHandle { refresh: () => Promise<void>; destroy: () => void }

const ratioOptionsHtml = (): string =>
  VIDEO_RATIO_OPTIONS.map((o) => `<option value="${escHtml(o.value)}">${escHtml(o.label)}</option>`).join('');
const renderModeOptionsHtml = (): string =>
  VIDEO_RENDER_MODE_OPTIONS.map((o) => `<option value="${escHtml(o.value)}">${escHtml(o.label)}</option>`).join('');
const transitionOptionsHtml = (): string =>
  VIDEO_TRANSITION_OPTIONS.map((o) => `<option value="${escHtml(o.value)}">${escHtml(o.label)}</option>`).join('');
const themeOptionsHtml = (): string =>
  VIDEO_THEMES.map((t) => `<option value="${escHtml(t)}">${escHtml(t)}</option>`).join('');
const voiceOptionsHtml = (): string =>
  VOICE_OPTIONS.map((v) => `<option value="${escHtml(v.value)}">${escHtml(v.label)}</option>`).join('');

function stageHtml(v: VideoStatusView): string {
  if (!v.mp4Exists || !v.mp4Path) {
    return v.exists ? '<p class="action-hint">分镜已就绪，MP4 尚未合成——合成后可在此试片。</p>' : '';
  }
  const chapters = v.chapters.length
    ? `<div class="dv-vp-chapters">${v.chapters
      .map((c) => `<button class="chip dv-vp-ch" type="button" data-vp-ch="${c.t}" title="${escHtml(c.label)}">${escHtml(c.ts)} ${escHtml(c.label)}</button>`)
      .join('')}</div>`
    : '';
  return `<video class="dv-vp-video" data-vp="video" controls preload="metadata" src="${escHtml(mediaUrl(v.mp4Path))}"></video>${chapters}`;
}

function boardHtml(v: VideoStatusView): string {
  const rows = v.slides.map((s) => `<tr class="dv-vp-row${s.overflowWarn ? ' is-warn' : ''}">
      <td>${escHtml(s.slideId)}</td><td>${escHtml(s.title)}</td>
      <td>${escHtml(s.kind)}</td><td>${formatClock(s.durationS)}</td>
      <td>${escHtml(s.speech) || '<span class="muted">静默展示</span>'}${s.overflowWarn ? ' <span class="badge warn">溢出</span>' : ''}</td>
    </tr>`).join('');
  const unmapped = v.unmapped.length
    ? `<div class="dv-vp-unmapped"><b>⚠ 未自动进片 ${v.unmapped.length} 项</b>（表格/外图等，导出轻量包后可在剪映手动补镜）
        <ul>${v.unmapped.map((u) => `<li>[${escHtml(u.type)}] ${escHtml(u.summary)}${u.section ? ` · ${escHtml(u.section)}` : ''}${u.reason ? ` — ${escHtml(u.reason)}` : ''}</li>`).join('')}</ul></div>`
    : '';
  const table = rows
    ? `<table class="dv-vp-table"><thead><tr><th>卡</th><th>标题</th><th>类型</th><th>时长</th><th>台词</th></tr></thead><tbody>${rows}</tbody></table>`
    : '<p class="action-hint">尚无分镜。</p>';
  return `${unmapped}${table}`;
}

export function mountVideoPanel(host: HTMLElement, opts: VideoPanelOptions): VideoPanelHandle {
  host.innerHTML = `<div class="dv-vp">
      <div class="action-row dv-vp-bar">
        <select class="input dv-vp-sel" data-vp="ratio" aria-label="视频画幅">${ratioOptionsHtml()}</select>
        <select class="input dv-vp-sel" data-vp="mode" aria-label="渲染模式">${renderModeOptionsHtml()}</select>
        <select class="input dv-vp-sel" data-vp="theme" aria-label="视频主题">${themeOptionsHtml()}</select>
        <select class="input dv-vp-sel" data-vp="voice" aria-label="讲解声线">${voiceOptionsHtml()}</select>
        <button class="btn btn-primary" type="button" data-vp="render">🎬 合成讲解视频</button>
        <button class="btn btn-ghost" type="button" data-vp="refresh" style="margin-left:auto">刷新</button>
      </div>
      <details class="dv-vp-details" style="margin-bottom:8px">
        <summary>1. 预览并微调分镜（改口播/停留时长，不改原文）</summary>
        <div data-vp="sb-editor"></div>
      </details>
      <details class="dv-vp-details" style="margin-bottom:8px">
        <summary>2. 转场与 BGM 智能压低（默认继承风格基因）</summary>
        <div class="action-row" style="padding:8px 0;gap:8px;flex-wrap:wrap">
          <select class="input dv-vp-sel" data-vp="transition" aria-label="卡间转场">${transitionOptionsHtml()}</select>
          <input class="input" data-vp="bgm" placeholder="工作区内 BGM 相对路径（如 bgm/lofi.mp3，留空无 BGM）" aria-label="BGM 路径" style="flex:1;min-width:220px">
          <label style="display:inline-flex;align-items:center;gap:4px;font-size:12px">
            <span>音量(dB)</span>
            <input class="input" type="number" step="1" min="-40" max="0" value="-18" data-vp="bgm-db" style="width:68px">
          </label>
          <label style="display:inline-flex;align-items:center;gap:4px;font-size:12px">
            <input type="checkbox" data-vp="bgm-ducking" checked>
            <span>人声智能压低</span>
          </label>
        </div>
      </details>
      <p class="action-hint dv-vp-status" data-vp="status">读取中…</p>
      <div class="dv-vp-stage" data-vp="stage"></div>
      <div class="action-row dv-vp-acts">
        <button class="btn" type="button" data-vp="attach">📌 设为文章视频</button>
        <button class="btn" type="button" data-vp="export">📂 导出剪映轻量包</button>
        <span class="action-hint dv-vp-note">合成不会改动正文；绑定需先确认。</span>
      </div>
      <details class="dv-vp-details">
        <summary data-vp="summary">3. 已成片分镜与风险诊断</summary>
        <div data-vp="board"></div>
      </details>
    </div>`;

  const el = <T extends Element = HTMLElement>(key: string): T | null =>
    host.querySelector<T>(`[data-vp="${key}"]`);
  const ratioEl = el<HTMLSelectElement>('ratio');
  const modeEl = el<HTMLSelectElement>('mode');
  const themeEl = el<HTMLSelectElement>('theme');
  const voiceEl = el<HTMLSelectElement>('voice');
  const transEl = el<HTMLSelectElement>('transition');
  const bgmEl = el<HTMLInputElement>('bgm');
  const bgmDbEl = el<HTMLInputElement>('bgm-db');
  const bgmDuckEl = el<HTMLInputElement>('bgm-ducking');
  const sbHostEl = el('sb-editor');
  const statusEl = el('status');
  const stageEl = el('stage');
  const boardEl = el('board');
  const summaryEl = el('summary');
  const renderBtn = el<HTMLButtonElement>('render');
  const sbEditor = sbHostEl ? mountStoryboardEditor(sbHostEl, {
    getArticle: opts.getArticle,
    getRatio: () => ratioEl?.value || '16:9',
    getTheme: () => themeEl?.value || 'lapis',
    onDefaultsLoaded: (defs) => {
      if (transEl && defs.transition && transEl.value === 'none') {
        transEl.value = normalizeVideoTransition(defs.transition);
      }
      if (bgmDbEl && typeof defs.bgm_volume_db === 'number') {
        bgmDbEl.value = String(defs.bgm_volume_db);
      }
    },
  }) : null;
  let view: VideoStatusView = parseVideoStatus({});
  let destroyed = false;
  let busy = false;
  let themeTouched = false;

  const setStatus = (text: string): void => { if (statusEl) statusEl.textContent = text; };

  const paint = (next: VideoStatusView): void => {
    view = next;
    setStatus(videoStatusSummary(next));
    if (stageEl) stageEl.innerHTML = stageHtml(next);
    if (boardEl) boardEl.innerHTML = boardHtml(next);
    if (summaryEl) {
      summaryEl.textContent =
        `分镜与风险诊断（${next.slides.length} 卡 · ${next.overflowCount} 条溢出 · ${next.unmapped.length} 项未进片）`;
    }
    if (next.ratio && ratioEl) ratioEl.value = normalizeVideoRatio(next.ratio);
    if (next.renderer && modeEl) {
      modeEl.value = next.renderer === 'html_motion' ? 'html_motion' : 'pillow';
    }
    if (!themeTouched && next.theme && themeEl) themeEl.value = normalizeVideoTheme(next.theme);
  };

  const refresh = async (): Promise<void> => {
    const article = opts.getArticle();
    if (!article) {
      setStatus('先选择文章（右上文章下拉）');
      if (stageEl) stageEl.innerHTML = '';
      if (boardEl) boardEl.innerHTML = '';
      return;
    }
    setStatus('读取视频状态…');
    try {
      const next = await loadVideoStatus(article);
      if (destroyed) return;
      paint(next);
      if (!themeTouched && !next.theme && themeEl) {
        // 主题默认继承 style_lock.theme（两侧皆无锁时保持 lapis 缺省）
        const { lock } = await loadStyleLock(article);
        if (!destroyed && !themeTouched && themeEl && lock?.theme) {
          themeEl.value = normalizeVideoTheme(lock.theme);
        }
      }
    } catch (err) {
      if (isAbortError(err)) return;
      setStatus(`读取失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const doRender = async (): Promise<void> => {
    if (busy) return;
    const article = opts.getArticle();
    if (!article) return showToast('先选择文章（右上文章下拉）', 'err');
    busy = true;
    if (renderBtn) renderBtn.disabled = true;
    setStatus('正在合成讲解视频（TTS + 烙帧 + 封装，耗时数分钟）…');
    try {
      const jobId = await submitVideoRender(article, {
        ratio: ratioEl?.value,
        theme: themeEl?.value,
        voice: voiceEl?.value,
        renderMode: modeEl?.value,
        transition: transEl?.value,
        bgmPath: bgmEl?.value,
        bgmVolumeDb: bgmDbEl?.value,
        bgmDucking: bgmDuckEl?.checked ?? true,
      });
      const job = await waitForJob(jobId);
      const summary = videoJobSummary(job);
      showToast(summary.text, summary.ok ? 'ok' : 'err');
      if (!destroyed) await refresh();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      showToast(`视频合成失败：${msg}`, 'err');
      if (!destroyed) setStatus(`视频合成失败：${msg}`);
    } finally {
      busy = false;
      if (renderBtn) renderBtn.disabled = false;
    }
  };

  const doAttach = async (): Promise<void> => {
    const article = opts.getArticle();
    if (!article) return showToast('先选择文章（右上文章下拉）', 'err');
    if (!view.mp4Exists) return showToast('尚未合成 MP4，无法绑定', 'err');
    const ok = await confirmGate(
      '设为文章视频',
      `将把 ${view.mp4Path || 'MP4'} 写入 frontmatter.media，并在正文追加章节时间点锚（原文先落 5 槽备份）。`,
      '确认绑定',
    );
    if (!ok || destroyed) return;
    try {
      await attachVideoToArticle(article);
      showToast('已绑定至 frontmatter.media，可在发布中心打包', 'ok');
      await refresh();
    } catch (err) {
      showToast(`绑定失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const doExport = (): void => {
    const article = opts.getArticle();
    if (!article) return showToast('先选择文章（右上文章下拉）', 'err');
    if (!view.exists) return showToast('尚未生成视频物料，先合成一次', 'err');
    const a = document.createElement('a');
    a.href = videoExportPath(article);
    a.rel = 'noopener';
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast('轻量包开始下载（图卡底图 + 分段音频 + SRT + 分镜脚本）', 'ok');
  };

  host.addEventListener('click', (ev) => {
    const target = ev.target as Element | null;
    if (!target) return;
    const ch = target.closest<HTMLElement>('[data-vp-ch]');
    if (ch) {
      const video = host.querySelector<HTMLVideoElement>('[data-vp="video"]');
      if (video) {
        video.currentTime = chapterJumpTarget({ t: ch.getAttribute('data-vp-ch') }, view.durationS);
        void video.play?.()?.catch(() => undefined);
      }
      return;
    }
    const key = target.closest('[data-vp]')?.getAttribute('data-vp');
    if (key === 'render') void doRender();
    else if (key === 'refresh') void refresh();
    else if (key === 'attach') void doAttach();
    else if (key === 'export') doExport();
  });

  themeEl?.addEventListener('change', () => { themeTouched = true; });

  const unsubSse = sseOn('video.done', (data) => {
    if (destroyed) return;
    if (sameArticle(data.article, opts.getArticle())) void refresh();
  });

  void refresh();

  return {
    refresh,
    destroy: () => {
      destroyed = true;
      unsubSse();
      host.innerHTML = '';
    },
  };
}
