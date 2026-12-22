/**
 * `#publish`（发布中心）模态弹窗族：
 * 1. 从微信 URL 抓取文章弹窗（移出主头栏释放首屏空间）
 * 2. 反哺素材库三模式弹窗（全文 / 行段摘录 / AI 提炼）
 * 3. 排期周历只读弹窗（计划 / 已交付 / 已发布三态口径，结构化日格呈现）
 * 4. 批量打包平台选择弹窗
 * 5. 发布中心键盘流快捷键速查弹窗
 */

import { getJSON } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import { formatErrorMessage } from '../../core/error_map';
import { waitForPublishJob, type PodcastStatusPayload, type PublishApiClient } from './api';
import { bindPodcastEditorEvents, collectPodcastTurns, renderPodcastScriptEditor } from './podcast_editor';
import { BATCH_PACK_PLATFORMS, fbSlug } from './store';

function createModalShell(title: string, bodyHtml: string, footHtml: string): {
  overlay: HTMLDivElement;
  close: () => void;
} {
  const overlay = document.createElement('div');
  overlay.className = 'ms-pub2-modal-ov';
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.innerHTML = `<div class="ms-pub2-modal">
    <div class="ms-pub2-modal-head">
      <h3 class="ms-pub2-modal-title">${escHtml(title)}</h3>
      <button class="btn btn-ghost btn-sm" type="button" data-pub-close aria-label="关闭">✕</button>
    </div>
    <div class="ms-pub2-modal-body">${bodyHtml}</div>
    <div class="ms-pub2-modal-foot">${footHtml}</div>
  </div>`;

  const onKey = (ev: KeyboardEvent): void => {
    if (ev.key === 'Escape') {
      ev.stopPropagation();
      close();
    }
  };
  const close = (): void => {
    document.removeEventListener('keydown', onKey);
    window.removeEventListener('hashchange', close);
    overlay.remove();
  };
  overlay.addEventListener('click', (ev) => {
    if (ev.target === overlay || (ev.target as HTMLElement).closest('[data-pub-close]')) {
      close();
    }
  });
  document.addEventListener('keydown', onKey);
  window.addEventListener('hashchange', close);
  document.body.appendChild(overlay);
  return { overlay, close };
}

function renderPlanContent(raw: string): string {
  const lines = raw.split('\n').map((l) => l.trim()).filter(Boolean);
  const dayLines = lines.filter((l) => /^\d{2}-\d{2}\s+/.test(l));
  if (!dayLines.length) {
    return `<pre class="ms-pub2-plan-pre">${escHtml(raw || '暂无排期记录。')}</pre>`;
  }
  const summaryLines = lines.filter((l) => !/^\d{2}-\d{2}\s+/.test(l));
  const rowsHtml = dayLines
    .map((line) => {
      const m = line.match(/^(\d{2}-\d{2}\s+\S+)\s*·\s*(.+)$/);
      if (!m) return `<div class="ms-pub2-plan-day"><span>${escHtml(line)}</span></div>`;
      const isEmpty = /空窗|^—$/.test(m[2]);
      return `<div class="ms-pub2-plan-day">
        <span class="ms-pub2-plan-d">${escHtml(m[1])}</span>
        <span class="ms-pub2-plan-desc${isEmpty ? ' is-gap' : ''}">${escHtml(m[2])}</span>
      </div>`;
    })
    .join('');
  return `<div class="ms-pub2-plan-grid">${rowsHtml}</div>${
    summaryLines.length
      ? `<p class="ms-pub2-plan-summary">${escHtml(summaryLines.join(' · '))}</p>`
      : ''
  }`;
}

export async function openPlanModal(api: PublishApiClient): Promise<void> {
  const { overlay } = createModalShell(
    '排期周历（计划 / 已交付 / 已发布）',
    '<div data-plan-body><pre class="ms-pub2-plan-pre">加载排期中…</pre></div>',
    '<button class="btn btn-primary" type="button" data-pub-close>关闭</button>',
  );
  const bodyEl = overlay.querySelector<HTMLElement>('[data-plan-body]');
  try {
    const res = await api.getPlan();
    if (bodyEl) {
      bodyEl.innerHTML = renderPlanContent(res.text.trim());
    }
  } catch (err) {
    if (bodyEl) {
      bodyEl.innerHTML = `<pre class="ms-pub2-plan-pre">${escHtml(`加载排期失败：${err instanceof Error ? err.message : String(err)}`)}</pre>`;
    }
  }
}

export function openFetchModal(onFetch: (url: string) => Promise<void>): void {
  const bodyHtml = `
    <p class="ms-pub2-modal-hint">输入微信公众号文章链接，抓取后自动保存为可编辑 Markdown 草稿。</p>
    <input class="input ms-pub2-modal-input" type="url" data-pub-fetch-url placeholder="mp.weixin.qq.com/s/…" aria-label="微信文章链接">
    <p class="ms-pub2-modal-subhint">微信有频控；批量导入建议浏览器另存 HTML 走 CLI --html。</p>
    <p class="ms-pub2-modal-err" data-fetch-err></p>
  `;
  const footHtml = `
    <button class="btn" type="button" data-pub-close>取消</button>
    <button class="btn btn-primary" type="button" data-pub-fetch-btn>开始抓取</button>
  `;
  const { overlay, close } = createModalShell('从微信 URL 抓取文章', bodyHtml, footHtml);
  const input = overlay.querySelector<HTMLInputElement>('[data-pub-fetch-url]');
  const btn = overlay.querySelector<HTMLButtonElement>('[data-pub-fetch-btn]');
  const errEl = overlay.querySelector<HTMLElement>('[data-fetch-err]');

  input?.focus();

  const submit = async (): Promise<void> => {
    const url = input?.value.trim() || '';
    if (!url) {
      if (errEl) errEl.textContent = '请输入微信文章链接';
      input?.focus();
      return;
    }
    if (errEl) errEl.textContent = '';
    if (btn) btn.disabled = true;
    try {
      close();
      await onFetch(url);
    } catch (err) {
      showToast(`抓取失败：${formatErrorMessage(err)}`, 'err');
    }
  };

  btn?.addEventListener('click', () => {
    void submit();
  });
  input?.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && !ev.isComposing) {
      ev.preventDefault();
      void submit();
    }
  });
}

export function openFeedbackModal(
  api: PublishApiClient,
  articlePath: string,
  articleTitle: string,
  onSuccess?: () => void,
): void {
  const slug = fbSlug(articlePath);
  const bodyHtml = `
    <p class="ms-pub2-modal-hint">将「${escHtml(articleTitle || slug)}」反哺沉淀进素材库，后续可在创作工坊直接复用。</p>
    <div class="ms-pub2-mode-list">
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-fb-mode" value="full" checked>
        <div><strong>全文入库</strong><span>保留完整正文与标题，适合作为长文参考底稿</span></div>
      </label>
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-fb-mode" value="excerpt">
        <div><strong>按行摘录</strong><span>只截取指定起止行号片段进入素材库</span></div>
      </label>
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-fb-mode" value="distill">
        <div><strong>AI 提炼金句</strong><span>自动抽取核心观点与可复用论据</span></div>
      </label>
    </div>
    <div class="ms-pub2-line-range" data-fb-range hidden>
      <label class="field"><span>起始行</span><input class="input" type="number" min="1" value="1" data-fb-start></label>
      <label class="field"><span>结束行</span><input class="input" type="number" min="1" value="40" data-fb-end></label>
    </div>
    <p class="ms-pub2-modal-err" data-fb-err></p>
  `;
  const footHtml = `
    <button class="btn" type="button" data-pub-close>取消</button>
    <button class="btn btn-primary" type="button" data-fb-submit>沉淀到素材库</button>
  `;
  const { overlay, close } = createModalShell('反哺到素材库', bodyHtml, footHtml);
  const rangeEl = overlay.querySelector<HTMLElement>('[data-fb-range]');
  const errEl = overlay.querySelector<HTMLElement>('[data-fb-err]');
  const submitBtn = overlay.querySelector<HTMLButtonElement>('[data-fb-submit]');

  overlay.addEventListener('change', (ev) => {
    const input = ev.target as HTMLInputElement;
    if (input.name === 'ms-pub2-fb-mode' && rangeEl) {
      rangeEl.hidden = input.value !== 'excerpt';
    }
  });

  submitBtn?.addEventListener('click', async () => {
    const mode =
      (overlay.querySelector<HTMLInputElement>('input[name="ms-pub2-fb-mode"]:checked')?.value as
        | 'full'
        | 'excerpt'
        | 'distill') || 'full';
    const body: {
      slug: string;
      mode: 'full' | 'excerpt' | 'distill';
      start_line?: number;
      end_line?: number;
    } = { slug, mode };
    if (mode === 'excerpt') {
      const start = Number(overlay.querySelector<HTMLInputElement>('[data-fb-start]')?.value || 0);
      const end = Number(overlay.querySelector<HTMLInputElement>('[data-fb-end]')?.value || 0);
      if (start < 1 || end < start) {
        if (errEl) errEl.textContent = '请填写有效的起止行号（起始行 ≥ 1 且结束行 ≥ 起始行）';
        return;
      }
      body.start_line = start;
      body.end_line = end;
    }
    if (errEl) errEl.textContent = '';
    submitBtn.disabled = true;
    try {
      const res = await api.feedbackToMaterial(body);
      close();
      showToast(
        res.dedup ? '素材库已有相同记录（幂等命中）' : '已反哺入素材库',
        res.dedup ? 'info' : 'ok',
      );
      window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source: 'publish-feedback' } }));
      // 立即刷新侧栏素材未读计数（即使用户尚未切到 #material）
      void getJSON<{ triage_unread?: number; counts?: { unread?: number } }>('/api/materials/facets')
        .then((f) => {
          const badge = document.getElementById('nav-badge-material');
          if (!badge || !f) return;
          const n = typeof f.triage_unread === 'number' ? f.triage_unread : Number(f.counts?.unread || 0);
          badge.hidden = !(n > 0);
          badge.textContent = n > 0 ? String(n) : '';
        })
        .catch(() => {});
      onSuccess?.();
    } catch (err) {
      if (errEl) errEl.textContent = err instanceof Error ? err.message : String(err);
      submitBtn.disabled = false;
    }
  });
}

export function openBatchPackModal(
  count: number,
  onConfirm: (platforms: string[]) => void,
): void {
  const selected = new Set<string>([BATCH_PACK_PLATFORMS[0].code]);
  const commonCodes = ['xhs', 'zhihu', 'channels', 'douyin'];
  const platButtons = BATCH_PACK_PLATFORMS.map((p, idx) => {
    const active = idx === 0;
    return `<button class="ms-pub2-plat-btn${active ? ' is-active' : ''}" type="button" role="checkbox" aria-checked="${active ? 'true' : 'false'}" data-pack-plat="${escHtml(p.code)}"><span class="ms-pub2-radio-dot" aria-hidden="true">${active ? '☑' : '☐'}</span> ${escHtml(p.label)}</button>`;
  }).join('');
  const bodyHtml = `
    <p class="ms-pub2-modal-hint">多选目标平台，为已选的 <b>${count}</b> 篇文章并发生成物料包（单平台失败不中断其余平台）。</p>
    <div style="display:flex;gap:8px;margin-bottom:8px">
      <button class="btn btn-sm" type="button" data-pack-select-common>全选常用</button>
      <button class="btn btn-sm btn-ghost" type="button" data-pack-clear>清空</button>
    </div>
    <div class="ms-pub2-plat-grid" role="group" aria-label="目标平台（多选）">${platButtons}</div>
    <p class="ms-pub2-modal-subhint" style="margin-top:8px">公众号请使用文章详情页的草稿箱推送。</p>
  `;
  const footHtml = `
    <button class="btn" type="button" data-pub-close>取消</button>
    <button class="btn btn-primary" type="button" data-pack-go>开始批量打包（1 个平台）</button>
  `;
  const { overlay, close } = createModalShell('选择批量打包平台（多选）', bodyHtml, footHtml);
  const goBtn = overlay.querySelector<HTMLButtonElement>('[data-pack-go]');

  const syncButtons = (): void => {
    overlay.querySelectorAll<HTMLButtonElement>('[data-pack-plat]').forEach((b) => {
      const code = b.dataset.packPlat || '';
      const active = selected.has(code);
      b.classList.toggle('is-active', active);
      b.setAttribute('aria-checked', active ? 'true' : 'false');
      const dot = b.querySelector('.ms-pub2-radio-dot');
      if (dot) dot.textContent = active ? '☑' : '☐';
    });
    if (goBtn) {
      goBtn.disabled = selected.size === 0;
      goBtn.textContent =
        selected.size > 0 ? `开始批量打包（${selected.size} 个平台）` : '请至少选 1 个平台';
    }
  };

  overlay.addEventListener('click', (ev) => {
    const el = ev.target as HTMLElement;
    if (el.closest('[data-pack-select-common]')) {
      for (const p of BATCH_PACK_PLATFORMS) {
        if (commonCodes.includes(p.code)) selected.add(p.code);
      }
      if (selected.size === 0 && BATCH_PACK_PLATFORMS.length) {
        selected.add(BATCH_PACK_PLATFORMS[0].code);
      }
      syncButtons();
      return;
    }
    if (el.closest('[data-pack-clear]')) {
      selected.clear();
      syncButtons();
      return;
    }
    const btn = el.closest<HTMLButtonElement>('[data-pack-plat]');
    if (!btn) return;
    const code = btn.dataset.packPlat || '';
    if (!code) return;
    if (selected.has(code)) selected.delete(code);
    else selected.add(code);
    syncButtons();
  });

  goBtn?.addEventListener('click', () => {
    const chosen = Array.from(selected);
    if (!chosen.length) return;
    close();
    onConfirm(chosen);
  });
}

export function openPublishKbdModal(): void {
  const rows = [
    ['/', '聚焦文章搜索框'],
    ['J / K / ↑↓←→', '移动卡片或行焦点游标'],
    ['Space', '展开 / 收起右侧文章快览抽屉'],
    ['X', '勾选 / 取消勾选当前文章'],
    ['Enter', '直达同屏审改工作台'],
    ['Esc', '依次关闭弹窗 / 抽屉 / 清空选中'],
  ]
    .map(
      ([k, desc]) =>
        `<div class="ms-pub2-kbd-row"><kbd>${escHtml(k)}</kbd><span>${escHtml(desc)}</span></div>`,
    )
    .join('');
  createModalShell(
    '发布中心快捷键',
    `<div class="ms-pub2-kbd-list">${rows}</div>`,
    '<button class="btn btn-primary" type="button" data-pub-close>知道了</button>',
  );
}

export async function openPodcastModal(
  api: PublishApiClient,
  articlePath: string,
  articleTitle: string,
): Promise<void> {
  const bodyHtml = `
    <p class="ms-pub2-modal-hint">为「${escHtml(articleTitle || articlePath)}」生成双声线对谈 MP3 与逐字稿（支持先生成脚本并逐轮审改后再合成）。</p>
    <div class="ms-pub2-mode-list" style="margin-bottom:10px">
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-pod-mode" value="ai" checked>
        <div><strong>AI 编排对谈</strong><span>由主讲与追问双人拆解文章（AI 未配置时自动降级）</span></div>
      </label>
      <label class="ms-pub2-mode-opt">
        <input type="radio" name="ms-pub2-pod-mode" value="deterministic">
        <div><strong>零成本确定性对谈</strong><span>按文章章节直接生成双人对谈，不调用大模型</span></div>
      </label>
    </div>
    <div data-pod-editor-wrap style="margin-bottom:10px"></div>
    <div data-pod-player><p class="ms-pub2-modal-subhint">查询播客状态中…</p></div>
    <p class="ms-pub2-modal-err" data-pod-err></p>
  `;
  const footHtml = `
    <button class="btn" type="button" data-pub-close>关闭</button>
    <button class="btn" type="button" data-pod-script>① 生成可编辑脚本</button>
    <button class="btn btn-primary" type="button" data-pod-go>② 合成双人播客</button>
  `;
  const { overlay } = createModalShell('双人对话播客', bodyHtml, footHtml);
  const editorWrap = overlay.querySelector<HTMLElement>('[data-pod-editor-wrap]');
  const playerEl = overlay.querySelector<HTMLElement>('[data-pod-player]');
  const errEl = overlay.querySelector<HTMLElement>('[data-pod-err]');
  const scriptBtn = overlay.querySelector<HTMLButtonElement>('[data-pod-script]');
  const goBtn = overlay.querySelector<HTMLButtonElement>('[data-pod-go]');
  if (editorWrap) bindPodcastEditorEvents(editorWrap);

  const paintStatus = (st?: PodcastStatusPayload): void => {
    if (editorWrap && Array.isArray(st?.turns) && st.turns.length) {
      editorWrap.innerHTML = renderPodcastScriptEditor(st.turns);
    }
    if (!playerEl) return;
    if (st?.has_audio && st.audio_rel) {
      const url = `/api/tts/file?id=${encodeURIComponent(st.audio_rel)}&t=${Date.now()}`;
      const secs = Math.round(Number(st.duration_s || 0));
      const meta = `${st.turns_count || 0} 轮对话 · 约 ${secs}s${st.mode ? ` · ${st.mode}` : ''}`;
      playerEl.innerHTML = `
        <audio controls style="width:100%;margin:6px 0" src="${escHtml(url)}"></audio>
        <div class="ms-pub2-modal-subhint" style="display:flex;justify-content:space-between;align-items:center">
          <span>${escHtml(meta)}</span>
          <a class="btn btn-sm" href="${escHtml(url)}" download="podcast.mp3">下载 MP3</a>
        </div>
      `;
      if (goBtn) goBtn.textContent = '② 按当前脚本重新合成';
    } else {
      playerEl.innerHTML = '<p class="ms-pub2-modal-subhint">尚未生成播客音频：可先点「① 生成可编辑脚本」审改，或直接点「② 合成双人播客」。</p>';
    }
  };

  const refreshStatus = async (): Promise<void> => {
    if (!api.getPodcastStatus) { paintStatus(); return; }
    try {
      paintStatus(await api.getPodcastStatus(articlePath));
    } catch (err) {
      if (errEl) errEl.textContent = err instanceof Error ? err.message : String(err);
    }
  };

  const currentMode = (): 'ai' | 'deterministic' =>
    overlay.querySelector<HTMLInputElement>('input[name="ms-pub2-pod-mode"]:checked')?.value === 'deterministic'
      ? 'deterministic'
      : 'ai';

  scriptBtn?.addEventListener('click', async () => {
    if (!api.renderPodcast) return;
    if (errEl) errEl.textContent = '';
    scriptBtn.disabled = true;
    if (goBtn) goBtn.disabled = true;
    scriptBtn.textContent = '生成脚本中…';
    try {
      const { job_id } = await api.renderPodcast({ article: articlePath, mode: currentMode(), stage: 'script' });
      const job = await waitForPublishJob(api, job_id);
      if (job.status === 'failed') {
        if (errEl) errEl.textContent = job.error || '脚本生成失败';
        showToast(`脚本生成失败：${job.error || '未知错误'}`, 'err');
      } else {
        showToast('对谈脚本已生成，可直接编辑后合成音频', 'ok');
        await refreshStatus();
      }
    } catch (err) {
      if (errEl) errEl.textContent = err instanceof Error ? err.message : String(err);
    } finally {
      scriptBtn.disabled = false;
      if (goBtn) goBtn.disabled = false;
      scriptBtn.textContent = '① 重新生成脚本';
    }
  });

  goBtn?.addEventListener('click', async () => {
    if (!api.renderPodcast) return;
    if (errEl) errEl.textContent = '';
    const editedTurns = editorWrap ? collectPodcastTurns(editorWrap) : [];
    const stage: 'audio' | 'full' = editedTurns.length > 0 ? 'audio' : 'full';
    goBtn.disabled = true;
    if (scriptBtn) scriptBtn.disabled = true;
    goBtn.textContent = '合成中…';
    try {
      const { job_id } = await api.renderPodcast({
        article: articlePath,
        mode: currentMode(),
        stage,
        ...(editedTurns.length > 0 ? { turns: editedTurns } : {}),
      });
      showToast('已入队双人播客合成（进度见右上任务中心）', 'ok');
      const job = await waitForPublishJob(api, job_id);
      if (job.status === 'failed') {
        if (errEl) errEl.textContent = job.error || '播客合成失败';
        showToast(`播客合成失败：${job.error || '未知错误'}`, 'err');
      } else {
        showToast('双人播客合成完成', 'ok');
        await refreshStatus();
      }
    } catch (err) {
      if (errEl) errEl.textContent = err instanceof Error ? err.message : String(err);
    } finally {
      goBtn.disabled = false;
      if (scriptBtn) scriptBtn.disabled = false;
      if (goBtn.textContent === '合成中…') goBtn.textContent = '② 合成双人播客';
    }
  });

  await refreshStatus();
}
